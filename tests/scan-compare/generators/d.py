import pyarrow as pa, numpy as np, os, glob, shutil
import tempfile
from pyiceberg.catalog.sql import SqlCatalog
import pyarrow.parquet as pq, pyarrow.fs as pafs
# The folder that s3sim serves.
S3=os.path.abspath(os.environ.get('S3_DIR') or os.path.join(tempfile.gettempdir(),'iceblood-tests/s3')); os.makedirs(S3,exist_ok=True)
_W=pq.ParquetWriter
class W(_W):
    def __init__(s,*a,**k):
        k['write_page_index']=True; super().__init__(*a,**k)
pq.ParquetWriter=W
from pyiceberg.io.pyarrow import PyArrowFileIO
class M(PyArrowFileIO):
    def _initialize_fs(s,scheme,netloc=None): return pafs.LocalFileSystem()
    def new_input(s,l): return super().new_input(l.replace('s3://lake',S3+'/lake'))
    def new_output(s,l): return super().new_output(l.replace('s3://lake',S3+'/lake'))
import sys; sys.modules['mio']=type(sys)('mio'); sys.modules['mio'].M=M
root=S3+'/lake/dec'
shutil.rmtree(root,ignore_errors=True); os.makedirs(root+'/lineitem/data'); os.makedirs(root+'/lineitem/metadata')
cat=SqlCatalog('c',uri='sqlite:///'+S3+'/c.db',warehouse='s3://lake/dec',**{'py-io-impl':'mio.M'})
try: cat.create_namespace('n')
except Exception: pass
rng=np.random.default_rng(1); N=200_000
from decimal import Decimal
import pyarrow.compute as pc
def dec(v,p,sc,m): 
    return pa.array([None if x else Decimal(int(a)).scaleb(-sc) for a,x in zip(v,m)],pa.decimal128(p,sc))
def tab(k):
    none=np.zeros(N,bool)
    a=np.sort(rng.integers(-10**9,10**9,N)); b=rng.integers(-10**14,10**14,N)
    return pa.table({'id':np.arange(N)+k*N,'a':dec(a,9,2,none),'b':dec(b,15,3,rng.random(N)<.1),'c':dec(np.arange(N)-N//2,18,4,none),'s':[f's{x%97}' for x in range(N)]})
t0=tab(0)
try: cat.drop_table('n.lineitem')
except Exception: pass
t=cat.create_table('n.lineitem',schema=t0.schema,location='s3://lake/dec/lineitem',properties={'write.parquet.row-group-limit':'20000','write.parquet.page-row-limit':'1000','write.target-file-size-bytes':'2000000000'})
for k in range(3): t.append(tab(k) if k else t0)
m=t.metadata_location; print(m)
for f in glob.glob(root+'/lineitem/data/*'): print(os.path.getsize(f)); 
import pyarrow.parquet as pq
f=glob.glob(root+'/lineitem/data/*.parquet')[0]; p=pq.ParquetFile(f); print(p.metadata, p.metadata.row_group(0).column(0).has_column_index, p.metadata.row_group(0).column(0).has_offset_index)

import json
v=m.split('/')[-1]; d=root+'/lineitem/metadata/'
shutil.copy(d+v,d+'v1.metadata.json'); open(d+'version-hint.text','w').write('1')
