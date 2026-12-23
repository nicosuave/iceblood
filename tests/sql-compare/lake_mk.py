import sys,os,shutil,glob,datetime
import pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
src,name=sys.argv[1],sys.argv[2]
w=os.path.abspath(f'lake/{name}'); os.makedirs(w,exist_ok=True)
cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}')
cat.create_namespace('m')
for f in sorted(glob.glob(f'{src}/*.parquet')):
    t=os.path.basename(f)[:-8]; a=pq.read_table(f)
    ice=cat.create_table(f'm.{t}',a.schema,location=f'file://{w}/{t}')
    ice.append(a)
    md=cat.load_table(f'm.{t}').metadata_location.replace('file://','')
    shutil.copy(md,f'{w}/{t}/metadata/v1.metadata.json'); open(f'{w}/{t}/metadata/version-hint.text','w').write('1')
    print(t,a.num_rows,flush=True)
