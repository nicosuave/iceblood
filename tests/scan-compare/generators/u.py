s=open(__import__('os').path.dirname(__import__('os').path.abspath(__file__))+'/d.py').read(); i=s.index("rng=np")
exec(s[:i].replace('/lake/dec','/lake/uuid').replace('/c.db','/u.db'))
from pyiceberg.schema import Schema
from pyiceberg.types import *
rng=np.random.default_rng(4); N=60000
def tab(k,sch):
    pre=[b'\x00'*8,b'\xff'*8,b'\x80abcdefg',b'\x7fabcdefg']
    r=rng.integers(0,256,(N,8),dtype=np.uint8).tobytes()
    full=rng.integers(0,256,(N,16),dtype=np.uint8).tobytes()
    u=[None if i%50==0 else (pre[i%4]+r[i*8:i*8+8] if i%3 else full[i*16:i*16+16]) for i in range(N)]
    b=[None if i%41==0 else (b'' if i%97==0 else pre[i%4][:i%9]+r[i*8:i*8+i%8]) for i in range(N)]
    f=[None if x is None else x[:12] for x in u]
    t=pa.array([None if x%30==0 else int(x) for x in rng.integers(0,86400_000_000,N)],pa.time64('us'))
    return pa.Table.from_arrays([pa.array(np.arange(N)+k*N),pa.array(u,pa.binary(16)),pa.array(b,pa.large_binary()),pa.array(f,pa.binary(12)),t],names=['id','u','b','f','t']).cast(sch.as_arrow()) if False else pa.Table.from_arrays([pa.array(np.arange(N)+k*N),pa.array(u,pa.binary(16)).cast(sch.as_arrow().field('u').type) if not isinstance(sch.as_arrow().field('u').type,pa.UuidType) else pa.ExtensionArray.from_storage(pa.uuid(),pa.array(u,pa.binary(16))),pa.array(b,pa.large_binary()),pa.array(f,pa.binary(12)),t],names=['id','u','b','f','t'])
sch=Schema(NestedField(1,'id',LongType()),NestedField(2,'u',UUIDType()),NestedField(3,'b',BinaryType()),NestedField(4,'f',FixedType(12)),NestedField(5,'t',TimeType()))
os.makedirs(root+'/lineitem/data',exist_ok=True)
try: cat.drop_table('n.lineitem')
except Exception: pass
t=cat.create_table('n.lineitem',schema=sch,location='s3://lake/uuid/lineitem',properties={'write.parquet.row-group-limit':'20000','write.parquet.page-row-limit':'2000'})
for k in range(4): t.append(tab(k,sch))
m=t.metadata_location; v=m.split('/')[-1]; d=root+'/lineitem/metadata/'
shutil.copy(d+v,d+'v1.metadata.json'); open(d+'version-hint.text','w').write('1'); print('ok')
