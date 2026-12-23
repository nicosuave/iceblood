from place import TESTS
import os,shutil,random,subprocess,sys,duckdb,datetime as dt,pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *
from pyiceberg.partitioning import PartitionSpec,PartitionField
from pyiceberg.transforms import *
from concurrent.futures import ThreadPoolExecutor
BIN,N,seed=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); W=f'{TESTS}/tz{seed}'; rnd=random.Random(seed); shutil.rmtree(W,ignore_errors=True); os.makedirs(W)
con=duckdb.connect(); con.execute("set timezone='UTC'")
c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d')
utc=dt.timezone.utc
def ts():
    b=dt.datetime(rnd.choice([1969,1970,2023,2024]),rnd.randrange(1,13),rnd.randrange(1,29),rnd.randrange(24),rnd.randrange(60),rnd.randrange(60),rnd.choice([0,0,500000,1,rnd.randrange(10**6)]))
    return b if rnd.random()<.8 else b.replace(hour=0,minute=0,second=0,microsecond=0)
P=[ts() for _ in range(60)]
sch=Schema(NestedField(1,'id',LongType()),NestedField(2,'t',TimestampType()),NestedField(3,'z',TimestamptzType()),NestedField(4,'d',DateType()))
A=pa.schema([('id',pa.int64()),('t',pa.timestamp('us')),('z',pa.timestamp('us','UTC')),('d',pa.date32())])
specs=[PartitionSpec(),PartitionSpec(PartitionField(3,1000,MonthTransform(),'zm')),PartitionSpec(PartitionField(3,1000,DayTransform(),'zd')),PartitionSpec(PartitionField(3,1000,YearTransform(),'zy')),PartitionSpec(PartitionField(3,1000,HourTransform(),'zh')) ]
names=[]
for v,sp in enumerate(specs[:4]):
    n=4000; pick=lambda f: None if rnd.random()<.05 else f()
    r=[(i,pick(lambda:rnd.choice(P)),pick(lambda:rnd.choice(P).replace(tzinfo=utc)),pick(lambda:rnd.choice(P).date())) for i in range(n)]
    t=pa.table([pa.array([x[k] for x in r],A[k].type) for k in range(4)],schema=A)
    tb=c.create_table(f'd.t{v}',schema=sch,partition_spec=sp); tb.append(t); con.register(f'r{v}',t); con.execute(f'create table t{v} as select * from r{v}')
    m=c.load_table(f'd.t{v}').metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-14]); names.append(f't{v}')
def off(p):
    o=rnd.choice(['','+00','Z','+02','-05:30',' UTC','+0545']); return f"timestamptz '{p}{o}'"
def val(k):
    p=rnd.choice(P)
    if k=='z': return rnd.choice([off(p),off(p),f"timestamp '{p}'",f"date '{p.date()}'",f"'{p}+01'",f"timestamp with time zone '{p}'"])
    if k=='t': return rnd.choice([f"timestamp '{p}'",f"timestamp '{p}'",off(p),f"date '{p.date()}'"])
    return rnd.choice([f"date '{p.date()}'",off(p),f"timestamp '{p}'"])
def ex(k):
    e=k
    r=rnd.random()
    if r<.15: e=f"{k} + interval {rnd.randrange(1,40)} {rnd.choice(['day','month','hour','minute'])}"
    elif r<.25: e=f"date_trunc('{rnd.choice(['year','quarter','month','week','day'])}', {k})"
    elif r<.3: e=f"cast({k} as {rnd.choice(['date','timestamp','timestamptz','timestamp with time zone'])})"
    elif r<.35: e=f"coalesce({k}, {val(k)})"
    elif r<.4: e=f"cast({k} as timestamptz)"
    return e
def pred():
    k=rnd.choice('zzztd'); r=rnd.random()
    if r<.1: return f"{k} is {rnd.choice(['','not '])}null"
    if r<.2: return f"{ex(k)} in ({val(k)}, {val(k)})"
    if r<.3: return f"{ex(k)} between {val(k)} and {val(k)}"
    if r<.4: return f"{ex(k)} {rnd.choice(['<','<=','=','>','>=','<>'])} {rnd.choice('ztd')}"
    if r<.5: return f"{rnd.choice(['year','month','day','hour','minute','second'])}({rnd.choice('zt')}) {rnd.choice(['<','=','>'])} {rnd.randrange(30)}"
    return f"{ex(k)} {rnd.choice(['<','<=','=','>','>=','<>'])} {val(k)}"
def q():
    t=rnd.choice(names); w=' and '.join(pred() for _ in range(rnd.randrange(1,3))); r=rnd.random()
    if rnd.random()<.2: w=f"({w}) or {pred()}"
    if r<.3: return f"select id, {ex('z')}, {ex(rnd.choice('ztd'))} from {t} where {w} order by id limit 50"
    if r<.5: return f"select count(*), min({ex('z')}), max(z), min(t), count(distinct z) from {t} where {w}"
    if r<.65: return f"select {ex('z')} k, count(*) from {t} where {w} group by 1 order by 1 limit 30"
    if r<.8: u=rnd.choice(names); a,b=rnd.choice(['zz','zt','tz']); return f"select count(*), min(a.z), max(b.z) from {t} a join {u} b on a.{a}=b.{b} where a.id<300 and b.id<900"
    if r<.9: return f"select cast({ex('z')} as varchar), hour(z), cast(cast(z as timestamp) as time) from {t} where {w} order by id limit 20"
    return f"select id, {rnd.choice(['lag','lead','max','min'])}(z) over (order by id) from {t} where {w} order by id limit 30"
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
