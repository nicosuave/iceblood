# mk_s3.py DATA ROOT [ROWS]: the table `emb` of mk.py with s3://lake/emb inside, laid out below ROOT for `s3sim ROOT`.
import sys, os, shutil, glob, numpy as np, pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.io.pyarrow import PyArrowFileIO
from pyarrow.fs import LocalFileSystem, SubTreeFileSystem
D, S = sys.argv[1], os.path.abspath(sys.argv[2]); n = int(sys.argv[3]) if len(sys.argv) > 3 else 100000
class IO(PyArrowFileIO):
    def _initialize_fs(self, scheme, netloc=None): return SubTreeFileSystem(S, LocalFileSystem())
    @staticmethod
    def parse_location(location, *a): p = location.split('://', 1)[-1]; return 's3', p.split('/')[0], p
sys.modules['mk_s3'] = sys.modules['__main__']
T = f'{S}/lake/emb'; shutil.rmtree(T, ignore_errors=True); os.makedirs(T + '/data'); os.makedirs(T + '/metadata')
c = SqlCatalog('x', uri='sqlite:///:memory:', warehouse='s3://lake', **{'py-io-impl': 'mk_s3.IO'}); c.create_namespace('n')
x = np.load(f'{D}/x.npy', mmap_mode='r')[:n]; k = 100000; t = None
for i in range(0, n, k):
    a = np.asarray(x[i:i + k]); ids = np.arange(i, i + len(a))
    v = pa.ListArray.from_arrays(pa.array(np.arange(0, a.size + 1, a.shape[1], dtype=np.int32)), pa.array(a.reshape(-1)))
    b = pa.table({'id': pa.array(ids), 'emb': v, 'title': pa.array([f'title {j}' for j in ids])})
    if t is None: t = c.create_table('n.emb', schema=b.schema, location='s3://lake/emb')
    t.append(b)
# By name alone, as tables without a catalog are found.
m = sorted(glob.glob(T + '/metadata/*.metadata.json')); os.rename(m[-1], T + '/metadata/v1.metadata.json')
for f in m[:-1]: os.remove(f)
open(T + '/metadata/version-hint.text', 'w').write('1')
