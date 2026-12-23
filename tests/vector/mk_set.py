# mk_set.py DATA LAKE: DATA/q.npy and the Iceberg table `emb` from train.parquet and test.parquet of any VectorDBBench set, whole,
# with files of 100,000 rows. The table can be written to by iceblood.
import sys, os, glob, shutil, numpy as np, pyarrow as pa, pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
D, L = sys.argv[1:3]; os.makedirs(L, exist_ok=True); shutil.rmtree(L + '/emb', ignore_errors=True)
t = pq.read_table(D + '/test.parquet'); np.save(D + '/q.npy', t['emb'].combine_chunks().flatten().to_numpy().reshape(len(t), -1).astype(np.float32))
c = SqlCatalog('x', uri='sqlite:///:memory:', warehouse=L); c.create_namespace('n')
s = pa.schema([('id', pa.int64()), ('emb', pa.list_(pa.float32()))]); T = c.create_table('n.emb', schema=s, location=L + '/emb')
some = []
for b in pq.ParquetFile(D + '/train.parquet').iter_batches(25000):
    v = b.column('emb').flatten().to_numpy().astype(np.float32); at = np.arange(0, v.size + 1, v.size // len(b), dtype=np.int32)
    some.append(pa.table({'id': b.column('id').cast(pa.int64()), 'emb': pa.ListArray.from_arrays(pa.array(at), pa.array(v))}, schema=s))
    if len(some) == 4: T.append(pa.concat_tables(some)); some = []
if some: T.append(pa.concat_tables(some))
# The names a table without a catalog has.
shutil.copy(max(glob.glob(L + '/emb/metadata/*.metadata.json')), L + '/emb/metadata/v1.metadata.json')
open(L + '/emb/metadata/version-hint.text', 'w').write('1')
