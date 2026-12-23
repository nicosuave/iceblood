import sys; sys.path.insert(0,__import__('os').path.dirname(__import__('os').path.abspath(__file__))+'/../nested'); from fx import *
import random,subprocess,duckdb,datetime as dt
from pyiceberg.schema import Schema
from pyiceberg.types import *
rnd=random.Random(2); con=duckdb.connect()
sch=Schema(NestedField(1,'id',LongType()),NestedField(2,'u',UUIDType()),NestedField(3,'b',BinaryType()),NestedField(4,'m',TimeType()))
A=pa.schema([('id',pa.int64()),('u',pa.uuid()),('b',pa.binary()),('m',pa.time64('us'))])
n=6000; U=[rnd.randbytes(16) for _ in range(300)]; B=[rnd.randbytes(rnd.randrange(5)) for _ in range(200)]; T=[dt.time(rnd.randrange(24),rnd.randrange(60),1,3) for _ in range(200)]
nn=lambda P:[None if rnd.random()<.05 else rnd.choice(P) for _ in range(n)]
t=pa.table([pa.array(range(n),pa.int64()),pa.ExtensionArray.from_storage(pa.uuid(),pa.array(nn(U),pa.binary(16))),pa.array(nn(B),pa.binary()),pa.array(nn(T),pa.time64('us'))],schema=A); con.register('t',t)
shutil.rmtree(R+'wh/eqb',ignore_errors=True)
tb=cat.create_table('d.eqb',schema=sch,location='s3://wh/eqb'); tb.append(t); tb=cat.load_table('d.eqb'); w=Work(tb)
P=[]
for k,fid,ty,vals in [('u',2,pa.binary(16),U[:40]),('b',3,pa.binary(),B[:20]),('m',4,pa.time64('us'),T[:20])]:
    d=pa.table([pa.array(vals,ty)],schema=ids([k],[ty],[fid])); con.register('d_'+k,d)
    q,sz=w.put(f'eq-{k}.parquet',d); w.commit([w.dele(DataFileContent.EQUALITY_DELETES,q,sz,len(vals),Record(),equality_ids=[fid])]); P.append(k)
w.finish()
S3=store(); r=subprocess.run([sys.argv[1],'--warehouse','s3://wh','select count(*),sum(id),count(u),count(b),count(m) from eqb'],env=S3,capture_output=True,text=True)
W=' and '.join(f"({k} is null or {k}{'::blob' if k=='u' else ''} not in (select {k} from d_{k}))" for k in P).replace('u::blob','unhex(replace(u::varchar,\'-\',\'\'))')
want=[str(v) for v in con.execute(f'select count(*),sum(id),count(u),count(b),count(m) from t where {W}').fetchone()]; got=r.stdout.split()[1:2]
bad=got!=[','.join(want)]; print('DIFFERENT' if bad else 'same',got,want,r.stderr[:300]); sys.exit(bad)
