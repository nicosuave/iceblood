s=open(__import__('os').path.dirname(__import__('os').path.abspath(__file__))+'/d.py').read(); i=s.index("rng=np")
exec(s[:i].replace('/lake/dec','/lake/text').replace('/c.db','/t.db'))
rng=np.random.default_rng(9); N=120000
def tab(k):
    W=['','a','ab','abcdefgh','abcdefgh\0','abcdefghi','é','ÿz','日本語テキスト','zz','\x01','abcdefgz','Z']
    r=rng.integers(0,1<<30,N)
    s=[None if x%50==0 else (W[x%13] if x%7==0 else 'abcdefgh%08d'%(x%100000)) for x in r]
    t=[('k%06d'%(i+k*N//2) if k<3 else None) for i in range(N)]
    u=[None if x%3==0 else 'word%d comment %d'%(x%5000,x) for x in rng.integers(0,1<<30,N)]
    f=['red','green','blue',None][k%4]
    return pa.table({'id':np.arange(N)+k*N,'s':pa.array(s,pa.string()),'t':pa.array(t,pa.string()),'u':pa.array(u,pa.string()),'low':pa.array([['x','yy','longer than eight A','longer than eight B',None][i%5] for i in range(N)],pa.string()),'part':pa.array([f]*N,pa.string()),'v':rng.integers(0,1000,N)})
from pyiceberg.partitioning import *
from pyiceberg.transforms import IdentityTransform
for a in ['red','green','blue','null']: os.makedirs(root+f'/lineitem/data/part={a}',exist_ok=True)
try: cat.drop_table('n.lineitem')
except Exception: pass
t=cat.create_table('n.lineitem',schema=tab(0).schema,location='s3://lake/text/lineitem',properties={'write.parquet.row-group-limit':'40000','write.parquet.page-row-limit':'2000'})
with t.update_spec() as u: u.add_field('part',IdentityTransform(),'part')
for k in range(5): t.append(tab(k))
m=t.metadata_location; v=m.split('/')[-1]; d=root+'/lineitem/metadata/'
shutil.copy(d+v,d+'v1.metadata.json'); open(d+'version-hint.text','w').write('1'); print('ok')
