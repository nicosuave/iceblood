from place import TESTS
import random,os,shutil,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.partitioning import PartitionSpec,PartitionField
from pyiceberg.transforms import TruncateTransform,IdentityTransform
_i=pq.ParquetWriter.__init__
def init(self,*a,**k): k['write_page_index']=True; k['data_page_size']=500; k['use_dictionary']=False; k['write_batch_size']=100; _i(self,*a,**k)
pq.ParquetWriter.__init__=init
R=random.Random(7); A=['a','b','c','m','z','é','Ü','%','_',' ','日','x'*20]
def word(): return ''.join(R.choice(A) for _ in range(R.randrange(0,5)))
S=pa.schema([('id',pa.int64()),('s',pa.string()),('t',pa.string())])
w=f'{TESTS}/tx/lake'; shutil.rmtree(w,ignore_errors=True); os.makedirs(w)
cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
for name,mode in (('u1','sorted'),('u2','trunc'),('u3','ident')):
    ss=[None if R.random()<.03 else word() for _ in range(20000 if mode=='sorted' else 3000)]
    if mode=='sorted': ss.sort(key=lambda x:(x is None,(x or '').encode()))
    if mode=='ident': ss=[x if x is None else x[:1] for x in ss]
    a=pa.table({'id':list(range(len(ss))),'s':ss,'t':[None if R.random()<.05 else word() for _ in ss]},schema=S)
    pq.write_table(a,f'{w}/{name}.parquet')
    ice=cat.create_table(f'm.{name}',S,location=f'file://{w}/{name}',properties={'write.parquet.row-group-limit':'2000','write.parquet.page-row-limit':'200'})
    if mode!='sorted':
        with ice.update_spec() as u: u.add_field('s',TruncateTransform(2) if mode=='trunc' else IdentityTransform(),'p')
    parts=5 if mode=='sorted' else 1; n=len(ss)
    for p in range(parts):
        q=n*p//parts; ice.append(a.slice(q,n*(p+1)//parts-q))
    md=cat.load_table(f'm.{name}').metadata_location.replace('file://','')
    shutil.copy(md,f'{w}/{name}/metadata/v1.metadata.json'); open(f'{w}/{name}/metadata/version-hint.text','w').write('1')
# u4: one manifest a partition, as commits of one partition each give
ss=sorted([word()[:1] for _ in range(6000)]); a=pa.table({'id':list(range(6000)),'s':ss,'t':[None if R.random()<.05 else word() for _ in ss]},schema=S)
pq.write_table(a,f'{w}/u4.parquet'); ice=cat.create_table('m.u4',S,location=f'file://{w}/u4',properties={'write.parquet.row-group-limit':'2000'})
with ice.update_spec() as u: u.add_field('s',IdentityTransform(),'p')
import pyarrow.compute as pc
for v in sorted(set(ss)): ice.append(a.filter(pc.equal(a['s'],v)))
md=cat.load_table('m.u4').metadata_location.replace('file://',''); shutil.copy(md,f'{w}/u4/metadata/v1.metadata.json'); open(f'{w}/u4/metadata/version-hint.text','w').write('1')
