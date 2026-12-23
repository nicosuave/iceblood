import sys; sys.argv=['x']
s=open(__import__('os').path.dirname(__import__('os').path.abspath(__file__))+'/d.py').read(); i=s.index("rng=np"); 
s=s[:i].replace('/lake/dec','/lake/stat').replace('/c.db','/s.db')
exec(s)
import itertools
for a in ['eu','us','null','']:
  for y in [2020,2021,2022]: os.makedirs(root+f'/lineitem/data/reg={a}/yr={y}',exist_ok=True)
from pyiceberg.partitioning import PartitionSpec, PartitionField
from pyiceberg.transforms import IdentityTransform, BucketTransform
rng=np.random.default_rng(3); N=300000
def tab(k,null=True):
    st=np.where(np.arange(N)<N*0.8,'DONE',np.where(np.arange(N)<N*0.9,'OPEN','a string longer than sixteen characters '+'x'))
    st=[None if (null and i%1000==0 and i>N*.85) else x for i,x in enumerate(st.tolist())]
    st2=[None if (i>=N*.7 and i<N*.75) else x for i,x in enumerate(st)]
    return pa.table({'id':np.arange(N)+k*N,'st':pa.array(st2,pa.string()),'code':pa.array([None if i%50000==49999 else int(i//60000) for i in range(N)],pa.int32()),'reg':pa.array([['eu','us',None][k%3]]*N,pa.string()),'yr':pa.array([2020+k//2]*N,pa.int32()),'x':rng.random(N),'d':pa.array([18000+int(i//100000) for i in range(N)],pa.int32()).cast(pa.date32())})
try: cat.drop_table('n.lineitem')
except Exception: pass
t=cat.create_table('n.lineitem',schema=tab(0).schema,location='s3://lake/stat/lineitem',properties={'write.parquet.row-group-limit':'100000','write.parquet.page-row-limit':'5000'})
sc=t.schema()
with t.update_spec() as u: u.add_field('reg',IdentityTransform(),'reg'); u.add_field('yr',IdentityTransform(),'yr')
for k in range(6): t.append(tab(k))
import json
m=t.metadata_location; v=m.split('/')[-1]; d=root+'/lineitem/metadata/'
shutil.copy(d+v,d+'v1.metadata.json'); open(d+'version-hint.text','w').write('1'); print(m)
