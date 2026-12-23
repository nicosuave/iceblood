# makes an s3:// lake: writes locally, with s3:// paths inside, by a FileIO that maps s3://X to s3/X on disk
from place import TESTS
import sys,os,glob
import pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.io.pyarrow import PyArrowFileIO
from pyarrow.fs import LocalFileSystem,SubTreeFileSystem
R=os.environ.get('S3_DIR',os.path.abspath('s3'))
class IO(PyArrowFileIO):
    def _initialize_fs(self,scheme,netloc=None): return SubTreeFileSystem(R,LocalFileSystem())
    @staticmethod
    def parse_location(location,*a): 
        p=location.split('://',1)[-1]; return 's3',p.split('/')[0],p
if __name__=='__main__':
    src,name=sys.argv[1:3]; db=f'{TESTS}/cat_{name}.db'
    if os.path.exists(db): os.remove(db)
    cat=SqlCatalog('x',uri=f'sqlite:///{db}',warehouse=f's3://lake/{name}',**{'py-io-impl':'lake_s3_mk.IO'}); cat.create_namespace('m')
    for f in sorted(glob.glob(f'{src}/*.parquet')):
        t=os.path.basename(f)[:-8]; a=pq.read_table(f); d=f'{R}/lake/{name}/{t}'
        os.makedirs(d+'/data',exist_ok=True); os.makedirs(d+'/metadata',exist_ok=True)
        cat.create_table(f'm.{t}',a.schema,location=f's3://lake/{name}/{t}').append(a)
        md=cat.load_table(f'm.{t}').metadata_location.replace('s3:/',R)
        open(d+'/metadata/v1.metadata.json','w').write(open(md).read()); open(d+'/metadata/version-hint.text','w').write('1')
