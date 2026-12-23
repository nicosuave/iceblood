from place import TESTS
import os,shutil,random,subprocess,sys,duckdb,uuid,datetime as dt,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *
from pyiceberg.partitioning import PartitionSpec,PartitionField
from pyiceberg.transforms import *
seed=int(sys.argv[3]); W=f'{TESTS}/byt{seed}'; rnd=random.Random(seed); con=duckdb.connect(); shutil.rmtree(W,ignore_errors=True); os.makedirs(W+'/raw')
c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d')
T=['u','b','x','m','s']
U=[uuid.UUID(int=rnd.getrandbits(128)) for _ in range(40)]+[uuid.UUID(int=0),uuid.UUID(int=2**128-1),uuid.UUID(int=2**127)]
B=[bytes(rnd.choices(range(256),k=rnd.randrange(6))) for _ in range(40)]+[b'',b'\0',b'\xff\xfe',b'abc',b"it's\\"]
X=[bytes(rnd.choices(range(256),k=5)) for _ in range(40)]+[b'\0'*5,b'\xff'*5,b'hello']
M=[dt.time(0),dt.time(23,59,59,999999),dt.time(12)]+[dt.time(rnd.randrange(24),rnd.randrange(60),rnd.randrange(60),rnd.choice([0,5,500000,rnd.randrange(10**6)])) for _ in range(40)]
S=['','abc','é']+[f'w{i}' for i in range(20)]
P=dict(u=U,b=B,x=X,m=M,s=S)
R=dict(u=lambda:uuid.UUID(int=rnd.getrandbits(128)),b=lambda:bytes(rnd.choices(range(256),k=rnd.randrange(20))),x=lambda:bytes(rnd.choices(range(256),k=5)),m=lambda:dt.time(rnd.randrange(24),rnd.randrange(60),rnd.randrange(60),rnd.randrange(10**6)),s=lambda:str(rnd.random()))
sch=Schema(NestedField(1,'id',LongType()),NestedField(2,'u',UUIDType()),NestedField(3,'b',BinaryType()),NestedField(4,'x',FixedType(5)),NestedField(5,'m',TimeType()),NestedField(6,'s',StringType()))
A=pa.schema([('id',pa.int64()),('u',pa.uuid()),('b',pa.binary()),('x',pa.binary(5)),('m',pa.time64('us')),('s',pa.string())])
names=[]
for v in range(4):
    n=20000; cols={'id':list(range(n))}; few={k:rnd.random()<.6 for k in T}
    for k in T: cols[k]=[None if rnd.random()<.05 else (rnd.choice(P[k]) if few[k] or rnd.random()<.1 else R[k]()) for _ in range(n)]
    cols['u']=[None if z is None else z.bytes for z in cols['u']]
    if rnd.random()<.5: # clustered
        k=rnd.choice(T); o=sorted(range(n),key=lambda i:(False,cols[k][i]) if cols[k][i] is not None else (True,0)); cols={z:(cols[z] if z=='id' else [cols[z][i] for i in o]) for z in cols}
    t=pa.table([pa.array(cols[f.name],f.type if f.name!='u' else pa.binary(16)).cast(f.type) if f.name!='u' else pa.ExtensionArray.from_storage(pa.uuid(),pa.array(cols['u'],pa.binary(16))) for f in A],schema=A)
    nm=f't{v}'; tb=c.create_table('d.'+nm,schema=sch); f=f'{W}/raw/{nm}.parquet'
    kw=dict(use_dictionary=True)
    if rnd.random()<.5: kw=dict(use_dictionary=False,column_encoding={'u':rnd.choice(['PLAIN','DELTA_BYTE_ARRAY','BYTE_STREAM_SPLIT']),'x':rnd.choice(['PLAIN','DELTA_BYTE_ARRAY']),'b':rnd.choice(['PLAIN','DELTA_BYTE_ARRAY','DELTA_LENGTH_BYTE_ARRAY'])})
    try: kw2=dict(kw,bloom_filter_options={'u':{'ndv':20000},'x':True,'b':True}); pq.write_table(t,f,data_page_size=8000,row_group_size=7000,write_page_index=True,compression='zstd',**kw2)
    except TypeError: con.execute("select 1"); pq.write_table(t,f,data_page_size=8000,row_group_size=7000,write_page_index=True,compression='zstd',**kw)
    tb.add_files([f]); print(nm,kw,few)
    m=c.load_table('d.'+nm).metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-14])
    con.execute(f"create view {nm} as select * from read_parquet('{f}')"); names.append(nm)
def lit(k):
    z=rnd.choice(P[k]) if rnd.random()<.8 else R[k]()
    if k in 'bx': return "'"+''.join('\\x%02X'%q for q in z)+"'::blob"
    if k=='u': return rnd.choice(["uuid '%s'","'%s'","'{%s}'::uuid"])%z
    if k=='m': return rnd.choice(["time '%s'","'%s'"])%z.isoformat()
    return "'%s'"%z
def pred(pre=''):
    k=rnd.choice(T); q=pre+k; r=rnd.random()
    if r<.1: return f'{q} is not null'
    if r<.35: return f"{q} in ({','.join(lit(k) for _ in range(4))})"
    if r<.5: return f'{q} between {lit(k)} and {lit(k)}'
    if r<.6: return f'({q} < {lit(k)} or {pre}id < {rnd.randrange(20000)})'
    return f"{q} {rnd.choice(['=','=','<','>','<=','>=','<>'])} {lit(k)}"
bad=err=0; Q=int(sys.argv[2])
for i in range(Q):
    w=' and '.join(pred() for _ in range(rnd.randrange(3))) or '1=1'; nm=rnd.choice(names); x=rnd.choice(T); y=rnd.choice(T); k=rnd.randrange(9)
    if k==0: q=f"select count(*),count({x}),min({x}),max({x}),count(distinct {y}) from {nm} where {w}"
    elif k==1: q=f"select {x},{y},id from {nm} where {w} order by {x} {rnd.choice(['','desc'])} nulls last,id limit 15"
    elif k==2: q=f"select {x},count(*),max({y}),min(id) from {nm} where {w} group by 1 order by 1 nulls last limit 40"
    elif k==3: q=f"select count(*),sum(t.id),min(u.{x}) from {nm} t join {rnd.choice(names)} u on t.{x}=u.{x} where t.id<3000 and {pred('u.')}"
    elif k==4: q=f"select count(*),sum(id) from {nm} where {x} in (select {x} from {rnd.choice(names)} where id<500 and {w})"
    elif k==5: q=f"select {x}::varchar,coalesce({x},{lit(x)}),case when id%2=0 then {x} end,{x}=(select max({x}) from {nm}),id from {nm} where {w} order by id limit 10"
    elif k==6: q=f"select count(*) from (select {x} from {nm} where {w} {rnd.choice(['union','intersect','except','union all'])} select {x} from {rnd.choice(names)} where id<5000)"
    elif k==7: q=f"select id,{x},lag({x}) over (partition by {y} order by id),max({x}) over (partition by {y} order by id) from {nm} where id<3000 and {w} order by id limit 30"
    else: q=f"select hour(m),minute(m),count(*),max(second(m)),min((timestamp '2024-01-01 10:11:12.5')::time) from {nm} where {w} group by 1,2 order by 1 nulls last,2 limit 20"
    a=[sys.argv[1],'--warehouse',W+'/d',q]
    if rnd.random()<.3: a[1:1]=['--memory','1']
    r=subprocess.run(a,env={'PATH':'/usr/bin'},capture_output=True)
    try:
        cur=con.execute(q); cn=[z[0] for z in cur.description]; n=len(cn)
        want='\n'.join('|'.join('NULL' if z is None else z for z in l) for l in con.execute('select '+','.join(f'c{j}::varchar' for j in range(n))+f" from ({q}) z({','.join(f'c{j}' for j in range(n))})").fetchall())
    except Exception as e: want=None; we=str(e)[:80]
    out=r.stdout.decode()
    if r.returncode or want is None:
        if (r.returncode!=0)!=(want is None): err+=1; print('ERR',q,'\n  D',str(want)[:120] if want is not None else we,'\n  I',r.stderr.decode()[:140]) if err<9 else 0
        continue
    import csv,io
    g=list(csv.reader(io.StringIO(out)))[1:]; g='\n'.join('|'.join(l) for l in g)
    if g.strip('\n')!=want.strip('\n'): bad+=1; print('BAD',a[1:-1],q,'\n  D',repr(want[:200]),'\n  I',repr(g[:200])) if bad<6 else 0
print(Q,'queries',bad,'wrong',err,'one-sided errors',seed)
sys.exit(bool(bad))
