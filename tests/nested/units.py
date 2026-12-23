# Files whose times are in other units than the table's: units.py BIN SEED N
from place import TESTS
import os,shutil,random,subprocess,sys,csv,io,duckdb,datetime as dt,pyarrow as pa,pyarrow.parquet as pq
os.environ['PYICEBERG_DOWNCAST_NS_TIMESTAMP_TO_US_ON_WRITE']='true'
from concurrent.futures import ThreadPoolExecutor
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *
import pyiceberg.io.pyarrow as P
o=P._ConvertToIceberg.primitive
P._ConvertToIceberg.primitive=lambda s,t: TimeType() if pa.types.is_time32(t) else o(s,t)
i_=P._ConvertToIceberg.__init__
def _i(s,*a,**k): i_(s); s._downcast_ns_timestamp_to_us=True; s._format_version=2
P._ConvertToIceberg.__init__=_i
BIN,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); W=f'{TESTS}/units{seed}'; rnd=random.Random(seed); shutil.rmtree(W,ignore_errors=True); os.makedirs(W+'/f')
con=duckdb.connect(); con.execute("set timezone='UTC'")
c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d')
sch=Schema(NestedField(1,'id',LongType()),NestedField(2,'t',TimestampType()),NestedField(3,'c',TimeType()),NestedField(4,'l',ListType(5,TimestampType(),False)))
names=[]
for v in range(6):
    tb=c.create_table(f'd.t{v}',schema=sch); files=[]; base=0
    for f in range(3):
        n=rnd.choice([1,3000,9000]); few=rnd.random()<.5; sec=1_700_000_000
        def ms():
            if rnd.random()<.07: return None
            return (sec-rnd.choice([0,2*10**9])+rnd.randrange(40 if few else 10**6))*1000+rnd.choice([0,1,999])
        unit=rnd.choice(['ms','int96','us','ns']); T=[ms() for _ in range(n)]
        if rnd.random()<.4: T.sort(key=lambda x:(x is None,x or 0))
        L=[None if rnd.random()<.1 else [ms() for _ in range(rnd.randrange(4))] for _ in range(n)]
        at=pa.timestamp('ms') if unit=='ms' else pa.timestamp('us') if unit=='us' else pa.timestamp('ns')
        tab=pa.table({'id':pa.array(range(base,base+n),pa.int64()),'t':pa.array(T,pa.timestamp('ms')).cast(at),'c':pa.array([None if x is None else x%86400000 for x in T],pa.int32()).cast(pa.time32('ms')),'l':pa.array(L,pa.list_(pa.timestamp('ms'))).cast(pa.list_(at))})
        if unit in('us','ns'): tab=tab.set_column(2,'c',tab['c'].cast(pa.time64('us')))
        p=f'{W}/f/{v}_{f}.parquet'; di=rnd.random()<.5; kw={} if di or unit=='int96' else {'column_encoding':{'t':rnd.choice(['PLAIN','DELTA_BINARY_PACKED','BYTE_STREAM_SPLIT'])}}
        pq.write_table(tab,p,use_deprecated_int96_timestamps=unit=='int96',version='1.0' if unit=='ms' and rnd.random()<.5 else '2.6',data_page_version=rnd.choice(['1.0','2.0']),use_dictionary=di,row_group_size=rnd.choice([700,5000]),data_page_size=rnd.choice([1000,10**6]),write_page_index=rnd.random()<.5,compression=rnd.choice(['none','zstd','snappy']),store_schema=False,**kw)
        files.append(p); base+=n
    tb.add_files(files); con.execute(f"create table t{v} as select id,t::timestamp t,c::time c,l::timestamp[] l from read_parquet({files},union_by_name=true)")
    m=c.load_table(f'd.t{v}').metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-14]); names.append((f't{v}',base))
def q():
    t,n=rnd.choice(names); lit=lambda k: con.execute(f"select {k}::varchar from {t} where {k} is not null using sample 1 rows (reservoir,{rnd.randrange(9999)})").fetchone()
    def pred():
        k=rnd.choice('ttcs'); 
        if k=='s': a=rnd.randrange(n+1); return f'id between {a} and {a+rnd.randrange(3000)}'
        x=lit(k); x=x[0] if x else ('2024-01-01' if k=='t' else '10:00'); y=(lit(k) or [x])[0]; ty={'t':'timestamp','c':'time'}[k]
        return rnd.choice([f"{k} {rnd.choice(['<','=','>=','<>','>'])} {ty} '{x}'",f"{k} in ({ty} '{x}', {ty} '{y}')",f"{k} between {ty} '{x}' and {ty} '{y}'",f'{k} is null'])
    w=' and '.join(pred() for _ in range(rnd.choice([1,1,2]))); r=rnd.random()
    if r<.4: return f'select id,t,c,l::varchar as l from {t} where {w} order by id limit {rnd.choice([10,100000])}'
    if r<.6: return f'select count(*),min(t),max(t),count(distinct c),max(c),count(l) from {t} where {w}'
    if r<.7: return f'select t,count(*) from {t} where {w} group by 1 order by 1 limit 500'
    if r<.8: return f'select t,id from {t} order by t desc nulls last,id limit 20'
    if r<.9: return f'select count(*),sum(b.id) from {t} a join {t} b on a.t=b.t where a.id<200'
    return f'select u.x,count(*) from {t}, unnest(l) u(x) where {w} group by 1 order by 1 limit 300'
qs=[q() for _ in range(N)]
with ThreadPoolExecutor(3) as e: outs=list(e.map(lambda s:subprocess.run([BIN,'--warehouse',W+'/d',s],capture_output=True,text=True),qs))
bad=0
for s,r in zip(qs,outs):
    want=[['NULL' if x is None else str(x) for x in y] for y in con.execute(f'select columns(*)::varchar from ({s})').fetchall()]; got=list(csv.reader(io.StringIO(r.stdout)))[1:]
    if r.returncode or got!=want:
        bad+=1
        if bad<5: print('BAD',s,'\n',r.stderr[:200] if r.returncode else ([a for a,b in zip(got,want) if a!=b][:2],[b for a,b in zip(got,want) if a!=b][:2],len(got),len(want)))
print(N,'queries',bad,'wrong')
sys.exit(bool(bad))
