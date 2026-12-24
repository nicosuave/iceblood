# s3.py: copies the table of hn.py to a bucket for `s3sim`: hns3/hn/hn in the temporary directory, whose files name each
# other by s3://hn/hn/... . Then `s3sim TMP/hns3` serves it.
import glob,os,shutil,sys,tempfile,types,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.io.pyarrow import PyArrowFileIO
D=tempfile.gettempdir(); root=os.path.join(D,'hns3'); shutil.rmtree(root,ignore_errors=True); os.makedirs(root)
class Local(PyArrowFileIO):
    """Reads and writes s3://BUCKET/KEY as root/BUCKET/KEY."""
    def at(self,x): return 'file://'+x.replace('s3://',root+'/')
    # Manifests and snapshots name a file by its location, which must stay that of the bucket.
    def new_input(self,x): f=super().new_input(self.at(x)); f._location=x; return f
    def new_output(self,x): f=super().new_output(self.at(x)); f._location=x; return f
sys.modules['local_io']=types.ModuleType('local_io'); sys.modules['local_io'].Local=Local
c=SqlCatalog('x',uri=f'sqlite:///{root}/cat.db',warehouse='s3://hn',**{'py-io-impl':'local_io.Local'}); c.create_namespace('m'); t=None
for f in sorted(glob.glob(os.path.join(D,'hn/lake/hn/data/*.parquet'))):
    x=pq.read_table(f)
    if t is None: t=c.create_table('m.hn',x.schema,location='s3://hn/hn',properties={'write.parquet.row-group-limit':'125000'})
    t.append(x)
# PyIceberg names metadata as a catalog does; a directory table that we change has numbers there.
m=root+'/hn/hn/metadata'; last=t.metadata_location.replace('s3://',root+'/')
for f in glob.glob(m+'/*.metadata.json'):
    if f!=last: os.remove(f)
os.rename(last,m+'/v1.metadata.json'); open(m+'/version-hint.text','w').write('1')
