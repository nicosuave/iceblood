from place import TESTS
import os,shutil,random,subprocess,sys,duckdb,datetime as dt,pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *
from pyiceberg.partitioning import PartitionSpec,PartitionField
from pyiceberg.transforms import *
from concurrent.futures import ThreadPoolExecutor
BIN,N,seed=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); W=f'{TESTS}/nano{seed}'; rnd=random.Random(seed); shutil.rmtree(W,ignore_errors=True); os.makedirs(W)
con=duckdb.connect(); con.execute("set timezone='UTC'")
c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d')
utc=dt.timezone.utc
import calendar
import pyiceberg.schema as _s, pyiceberg.io.pyarrow as _p
# pyiceberg can't write format 3, so these tables say 2. Only the types matter here.
_s.Schema.check_format_version_compatibility=lambda *a: None
_o=_p._ConvertToIceberg.__init__
def _i(self,*a,**k): _o(self); self._downcast_ns_timestamp_to_us=False; self._format_version=3
_p._ConvertToIceberg.__init__=_i
import inspect
_p._raw=lambda s,k: getattr(s,k+'_raw') if s.physical_type.startswith('INT') else getattr(s,k)
exec(inspect.getsource(_p.data_file_statistics_from_parquet_metadata).replace('(statistics.min)','(_raw(statistics,"min"))').replace('(statistics.max)','(_raw(statistics,"max"))'),_p.__dict__)
def ts():
    b=calendar.timegm((rnd.choice([1969,1970,2023,2024]),rnd.randrange(1,13),rnd.randrange(1,29),rnd.randrange(24),rnd.randrange(60),rnd.randrange(60)))
    b-= b%86400 if rnd.random()<.25 else 0
    return b*10**9+rnd.choice([0,0,500,1,1500,499,999999999,999999500,999999499,500000000,rnd.randrange(10**9),rnd.randrange(10**6)*1000])
P=[ts() for _ in range(60)]
sch=Schema(NestedField(1,'id',LongType()),NestedField(2,'n',TimestampNanoType()),NestedField(3,'z',TimestamptzNanoType()),NestedField(4,'d',DateType()),NestedField(5,'u',TimestampType()))
A=pa.schema([('id',pa.int64()),('n',pa.timestamp('ns')),('z',pa.timestamp('ns','UTC')),('d',pa.date32()),('u',pa.timestamp('us'))])
specs=[PartitionSpec(),PartitionSpec(PartitionField(2,1000,MonthTransform(),'zm')),PartitionSpec(PartitionField(2,1000,DayTransform(),'zd')),PartitionSpec(PartitionField(3,1000,YearTransform(),'zy'))]
names=[]
for v,sp in enumerate(specs):
    n=3000; pick=lambda f: None if rnd.random()<.05 else f()
    r=[(i,pick(lambda:rnd.choice(P)),pick(lambda:rnd.choice(P)),pick(lambda:rnd.choice(P)//(86400*10**9)),pick(lambda:rnd.choice(P)//1000)) for i in range(n)]
    t=pa.table([pa.array([x[k] for x in r],pa.int32() if k==3 else pa.int64()).cast(A[k].type) for k in range(5)],schema=A)
    tb=c.create_table(f'd.t{v}',schema=sch,partition_spec=sp); tb.append(t); con.register(f'r{v}',t); con.execute(f'create table t{v} as select id,n,z::timestamptz_ns z,d,u from r{v}')
    m=c.load_table(f'd.t{v}').metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-14]); names.append(f't{v}')
def S(p,k): 
    t=dt.datetime(1970,1,1)+dt.timedelta(seconds=p//10**9); f=f'{p%10**9:09}'[:k]; return str(t)+(f'.{f}' if k else '')
def val(k):
    p=rnd.choice(P)
    if k=='z': return rnd.choice([f"timestamptz_ns '{S(p,9)}+00'",f"'{S(p,9)}'",f"date '{S(p,0)[:10]}'",f"timestamptz_ns '{S(p,3)}'"])
    if k=='n': return rnd.choice([f"timestamp_ns '{S(p,9)}'",f"timestamp_ns '{S(p,6)}'",f"timestamp '{S(p,6)}'",f"date '{S(p,0)[:10]}'",f"'{S(p,rnd.choice([7,9]))}'"])
    if k=='u': return rnd.choice([f"timestamp_ns '{S(p,9)}'",f"timestamp_ns '{S(p,6)}'",f"timestamp '{S(p,6)}'"])
    return rnd.choice([f"date '{S(p,0)[:10]}'",f"timestamp_ns '{S(p,9)}'",f"timestamp_ns '{S(p,0)[:10]}'"])
def ex(k):
    e=k; r=rnd.random()
    if k!='z':
        if r<.12: e=f"{k} + interval {rnd.randrange(1,40)} {rnd.choice(['day','month','hour','minute'])}"
        elif r<.24: e=f"date_trunc('{rnd.choice(['year','quarter','month','week','day'])}', {k})"
    if .24<r<.36: e=f"cast({k} as {rnd.choice(['timestamptz_ns'] if k=='z' else ['date','timestamp','timestamp_ns'])})"
    elif .36<r<.4: e=f"coalesce({k}, {val(k)})"
    return e
def pred():
    k=rnd.choice('nnnzdu'); r=rnd.random(); O='ndu' if k!='z' else 'z'
    if r<.08: return f"{k} is {rnd.choice(['','not '])}null"
    if r<.2: return f"{ex(k)} in ({val(k)}, {val(k)})"
    if r<.3: return f"{ex(k)} between {val(k)} and {val(k)}"
    if r<.4: return f"{ex(k)} {rnd.choice(['<','<=','=','>','>=','<>'])} {rnd.choice(O)}"
    if r<.5: return f"{rnd.choice(['year','month','day','hour','minute','second'])}(n) {rnd.choice(['<','=','>'])} {rnd.randrange(30)}"
    return f"{ex(k)} {rnd.choice(['<','<=','=','>','>=','<>'])} {val(k)}"
def q():
    t=rnd.choice(names); w=' and '.join(pred() for _ in range(rnd.randrange(1,3))); r=rnd.random(); k=rnd.choice('nz')
    if rnd.random()<.2: w=f"({w}) or {pred()}"
    if r<.3: return f"select id, {ex('n')}, {ex(rnd.choice('nzdu'))} from {t} where {w} order by id limit 50"
    if r<.5: return f"select count(*), min({ex(k)}), max(z), min(n), count(distinct z) from {t} where {w}"
    if r<.65: return f"select {ex(k)} k, count(*) from {t} where {w} group by 1 order by 1 limit 30"
    if r<.8: u=rnd.choice(names); a,b=rnd.choice(['zz','nn','nu','un','nd','dn']); return f"select count(*), min(a.z), max(b.n) from {t} a join {u} b on a.{a}=b.{b} where a.id<300 and b.id<900"
    if r<.9: return f"select cast({ex(k)} as varchar), hour(n), cast(n as time), cast(cast(n as varchar) as timestamp_ns) from {t} where {w} order by id limit 20"
    return f"select id, {rnd.choice(['lag','lead','max','min'])}({k}) over (order by n, id) from {t} where {w} order by id limit 30"
def run(s):
    r=subprocess.run([BIN,'--warehouse',W+'/d']+(['--memory','1'] if rnd.random()<.1 else [])+[s],capture_output=True,text=True); return r
qs=[q() for _ in range(N)]
with ThreadPoolExecutor(4) as ex_: outs=list(ex_.map(run,qs))
def fmt(x):
    return x
bad=err=both=0; seen=set()
for s,r in zip(qs,outs):
    try: d=[tuple('' if x is None else x for x in row) for row in con.execute('select '+'columns(*)::varchar'+f' from ({s})').fetchall()]; de=None
    except Exception as e: d=None; de=str(e)[:150]
    if r.returncode or d is None:
        if r.returncode and d is None: both+=1; continue
        err+=1; k=(r.stderr if r.returncode else 'DUCK '+de)[:90]
        if k not in seen: seen.add(k); print('ERR',s,'|',k)
        continue
    import csv,io
    g=[tuple('' if x=='NULL' else x for x in row) for row in list(csv.reader(io.StringIO(r.stdout),))][1:]
    if g!=d:
        bad+=1
        if bad<6: print('BAD',s,'\n ours',g[:3],len(g),'\n duck',d[:3],len(d))
print('queries',N,'bad',bad,'one-sided errors',err,'both fail',both)
sys.exit(bool(bad))
