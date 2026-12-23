from place import TESTS
import os,shutil,random,subprocess,sys,duckdb,uuid,datetime as dt,pyarrow as pa,glob
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *
from pyiceberg.partitioning import PartitionSpec,PartitionField
from pyiceberg.transforms import *
W=f'{TESTS}/bytpart'; rnd=random.Random(5); con=duckdb.connect(); shutil.rmtree(W,ignore_errors=True); os.makedirs(W)
c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d')
sch=Schema(NestedField(1,'id',LongType()),NestedField(2,'u',UUIDType()),NestedField(3,'b',BinaryType()),NestedField(4,'x',FixedType(5)),NestedField(5,'m',TimeType()))
n=3000; U=[uuid.UUID(int=rnd.getrandbits(128)) for _ in range(12)]; B=[bytes(rnd.choices(range(256),k=rnd.randrange(1,6))) for _ in range(12)]; X=[bytes(rnd.choices(range(256),k=5)) for _ in range(12)]; M=[dt.time(rnd.randrange(24),rnd.randrange(60),5,7) for _ in range(12)]
P=dict(u=U,b=B,x=X,m=M); g=lambda k:[None if rnd.random()<.05 else rnd.choice(P[k]) for _ in range(n)]
A=pa.schema([('id',pa.int64()),('u',pa.uuid()),('b',pa.binary()),('x',pa.binary(5)),('m',pa.time64('us'))])
u=g('u'); t=pa.table([pa.array(range(n),pa.int64()),pa.ExtensionArray.from_storage(pa.uuid(),pa.array([z and z.bytes for z in u],pa.binary(16))),pa.array(g('b'),pa.binary()),pa.array(g('x'),pa.binary(5)),pa.array(g('m'),pa.time64('us'))],schema=A)
con.register('src',t)
L={'u':2,'b':3,'x':4,'m':5}; names=[]
for k,tr,nm in [('u',IdentityTransform(),'ui'),('u',BucketTransform(8),'ub'),('b',IdentityTransform(),'bi'),('b',BucketTransform(8),'bb'),('b',TruncateTransform(2),'bt'),('x',BucketTransform(8),'xb'),('x',IdentityTransform(),'xi'),('m',IdentityTransform(),'mi'),('m',BucketTransform(8),'mb')]:
    try:
        tb=c.create_table('d.'+nm,schema=sch,partition_spec=PartitionSpec(PartitionField(L[k],1000,tr,'p'))); tb.append(t)
    except Exception as e: print('skip',nm,type(e).__name__,str(e)[:100]); continue
    m=c.load_table('d.'+nm).metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-14]); names.append((nm,k))
def lit(k,z): return "'"+''.join('\\x%02X'%q for q in z)+"'::blob" if k in 'bx' else f"'{z}'"
bad=0;N=0
def run(nm,q):
    global bad,N; N+=1
    r=subprocess.run([sys.argv[1],'--stats','--warehouse',W+'/d',q%nm],env={'PATH':'/usr/bin'},capture_output=True,text=True); w=','.join(str(z) for z in con.execute(q%'src').fetchall()[0]).replace('None','NULL')
    g=r.stdout.strip().split('\n')[-1]
    if g!=w: bad+=1; print('BAD',q%nm,g,w,r.stderr[:200])
    return r.stderr
for nm,k in names:
    for i in range(12):
        e=run(nm,f'select count(*),sum(id) from %s where {k}={lit(k,rnd.choice(P[k]))}')
        run(nm,f"select count(*),sum(id) from %s where {k} in ({','.join(lit(k,z) for z in rnd.sample(P[k],3))})")
        run(nm,f'select count(*),sum(id) from %s where {k}<{lit(k,rnd.choice(P[k]))}'); run(nm,f'select count(*),count(distinct {k}),sum(id) from %s')
    print(nm,[l for l in e.split('\n') if 'file' in l or 'prun' in l][:3])
# the file lacks the partition column
print(N,bad)
sys.exit(bool(bad))
