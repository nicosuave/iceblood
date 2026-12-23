import numpy as np, pyarrow as pa, os, shutil, datetime
from pyiceberg.catalog.sql import SqlCatalog
W=os.environ.get('ICEBLOOD_TEST_WAREHOUSE','/tmp/iceblood-test-warehouse')
os.makedirs(W)  # fails if it exists: delete it yourself to make the tables again
cat=SqlCatalog('x',uri=f'sqlite:///{W}/cat.db',warehouse=f'file://{W}')
cat.create_namespace('s')
def put(name,t):
    x=cat.create_table(('s',name),schema=t.schema,location=f'file://{W}/s/{name}'); x.append(t)
    import glob
    m=sorted(glob.glob(f"{W}/s/{name}/metadata/*.metadata.json"))[-1]; open(f"{W}/s/{name}/metadata/version-hint.text","w").write(os.path.basename(m)[:-len(".metadata.json")])
rng=np.random.default_rng(1)
n=6_000_000
def nul(a,t,p=.1): return pa.array(a,type=t,mask=rng.random(len(a))<p)
modes=np.array(['AIR','SHIP','RAIL','TRUCK','MAIL','FOB','REG AIR'])
put('lineitem',pa.table({
 'k':pa.array(np.arange(n)),'q':pa.array((rng.integers(1,51,n))).cast(pa.decimal128(19,0)).cast(pa.decimal128(21,2)).cast(pa.decimal128(15,2)),
 'price':pa.array(np.round(rng.random(n)*1e5,2)),'d':pa.array(rng.integers(8000,10600,n).astype('int32')).cast(pa.date32()),
 'mode':pa.array(modes[rng.integers(0,7,n)]),'comment':pa.array([f'comment {i*7919%n} blah' for i in range(n)])}))
m=200_003
ts=rng.integers(-10**15,2*10**15,m)
put('kinds',pa.table({
 'id':pa.array(np.arange(m)),'i':nul(rng.integers(-2**62,2**62,m),pa.int64()),'i32':nul(rng.integers(-2**31,2**31,m).astype('int32'),pa.int32()),
 'f':nul(rng.standard_normal(m),pa.float64()),'b':nul(rng.random(m)<.5,pa.bool_()),'dt':pa.array(rng.integers(-100000,100000,m).astype('int32'),mask=rng.random(m)<.1).cast(pa.date32()),
 'ts':pa.array(ts,mask=rng.random(m)<.1).cast(pa.timestamp('us')),'dec':pa.array(rng.integers(-10**12,10**12,m),mask=rng.random(m)<.1).cast(pa.decimal128(19,0)).cast(pa.decimal128(38,4)).cast(pa.decimal128(18,4)),
 't':pa.array([None if i%11==0 else '' if i%13==0 else 'zürich ☃ %d'%(i%5000) for i in range(m)])}))
