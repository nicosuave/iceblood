from fx import *
import random,subprocess,duckdb,decimal
from pyiceberg.schema import Schema
from pyiceberg.types import *
D=decimal.Decimal; decimal.getcontext().prec=60
rnd=random.Random(int(sys.argv[2])); con=duckdb.connect()
A=pa.schema([('id',pa.int64()),('q',pa.decimal128(38,2)),('k',pa.int64())])
NU=lambda s: pa.schema([f.with_nullable(True) for f in s])
n=6000; V=[D(x).scaleb(-2) for x in [0,1,-1,2**63-1,2**63,-2**63,-2**63-1,2**64,2**64+1,2**65,10**36]+[rnd.randrange(-10**37,10**37) for _ in range(60)]+[rnd.randrange(1000) for _ in range(40)]]
V+=[v+D(2**64).scaleb(-2) for v in V[:3]]
nn=lambda P:[None if rnd.random()<.05 else rnd.choice(P) for _ in range(n)]
t=pa.table([pa.array(range(n),pa.int64()),pa.array(nn(V),pa.decimal128(38,2)),pa.array(nn(list(range(5))),pa.int64())],schema=A); con.register('t',t)
shutil.rmtree(R+'wh/eqw',ignore_errors=True)
tb=cat.create_table('d.eqw',schema=Schema(NestedField(1,'id',LongType()),NestedField(2,'q',DecimalType(38,2)),NestedField(3,'k',LongType())),location='s3://wh/eqw'); tb.append(t); tb=cat.load_table('d.eqw'); w=Work(tb)
one=rnd.sample(V,12)+([None] if rnd.random()<.5 else []); two=[(rnd.choice(V+[None]),rnd.choice([0,1,2,3,4,None])) for _ in range(150)]
d=pa.table([pa.array(one,pa.decimal128(38,2))],schema=NU(ids(['q'],[pa.decimal128(38,2)],[2]))); con.register('d1',d)
q,sz=w.put('eq1.parquet',d); w.commit([w.dele(DataFileContent.EQUALITY_DELETES,q,sz,len(one),Record(),equality_ids=[2])])
d=pa.table([pa.array([a for a,_ in two],pa.decimal128(38,2)),pa.array([b for _,b in two],pa.int64())],schema=NU(ids(['q','k'],[pa.decimal128(38,2),pa.int64()],[2,3]))); con.register('d2',d)
q,sz=w.put('eq2.parquet',d); w.commit([w.dele(DataFileContent.EQUALITY_DELETES,q,sz,len(two),Record(),equality_ids=[2,3])])
w.finish()
W='not exists(from d1 where d1.q is not distinct from t.q) and not exists(from d2 where d2.q is not distinct from t.q and d2.k is not distinct from t.k)'
S3=store(); bad=0
for s in ['select count(*),sum(id),count(q),count(k) from T','select count(*),sum(id) from T where q>0','select q,count(*) c,sum(id) from T group by 1 order by 1 nulls last','select id from T where k=2 order by id']:
    r=subprocess.run([sys.argv[1],'--warehouse','s3://wh',s.replace('from T','from eqw')],env=S3,capture_output=True,text=True)
    g=[l for l in r.stdout.split('\n')[1:] if l and not l.startswith('time_us')]; e=[','.join('NULL' if x is None else format(x,'f') if isinstance(x,D) else str(x) for x in y) for y in con.execute(s.replace('from T','from (select * from t where '+W+')')).fetchall()]
    bad+=g!=e; print(g==e,len(e),r.stderr[:200] if r.returncode else '' if g==e else [(a,b) for a,b in zip(g,e) if a!=b][:3])
sys.exit(bool(bad))
