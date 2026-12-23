from place import TESTS
import numpy as np,pyarrow as pa,pyarrow.parquet as pq,os,shutil
from pyiceberg.catalog.sql import SqlCatalog
R=np.random.default_rng(3); w=f'{TESTS}/late/lake'; shutil.rmtree(w,ignore_errors=True); os.makedirs(w)
cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
def names(n,p): 
    a=np.char.add(p,R.integers(0,n,n).astype(str)); return pa.array(a,mask=R.random(n)<.03)
def dim(n,k): return pa.table(dict(k=pa.array(k),name=names(n,'n'),note=names(n,'a longer note about '),g=pa.array(R.integers(0,20,n)),v=pa.array(R.integers(0,10**6,n),mask=R.random(n)<.02)))
n=150000; u=R.permutation(n); d=u.copy(); i=R.integers(0,n,200); d[i]=d[R.integers(0,n,200)]
m=400000
T=dict(uniq=(dim(n,u),4),dup=(dim(n,d),3),fact=(pa.table(dict(id=pa.array(np.arange(m)),a=pa.array(R.integers(0,n,m),mask=R.random(m)<.01),b=pa.array(R.integers(0,n,m)),q=pa.array(R.integers(0,1000,m)),x=pa.array(R.integers(-10**9,10**9,m)),t=names(m,'t'))),5))
for name,(a,parts) in T.items():
    pq.write_table(a,f'{w}/{name}.parquet'); ice=cat.create_table(f'm.{name}',a.schema,location=f'file://{w}/{name}',properties={'write.parquet.row-group-limit':'20000'})
    for p in range(parts): q=len(a)*p//parts; ice.append(a.slice(q,len(a)*(p+1)//parts-q))
    md=cat.load_table(f'm.{name}').metadata_location.replace('file://','')
    shutil.copy(md,f'{w}/{name}/metadata/v1.metadata.json'); open(f'{w}/{name}/metadata/version-hint.text','w').write('1')
