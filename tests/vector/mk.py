# mk.py DATA LAKE [ROWS]: Iceberg tables of vectors. `emb` has the first ROWS of DATA/x.npy, which prepare.py makes.
import sys, os, shutil, numpy as np, pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
D, L = sys.argv[1:3]; n = int(sys.argv[3]) if len(sys.argv) > 3 else 100000
def table(name, tabs, props={}):
    shutil.rmtree(f'{L}/{name}', ignore_errors=True)
    c = SqlCatalog('x', uri='sqlite:///:memory:', warehouse=L); c.create_namespace('n')
    t = c.create_table(f'n.{name}', schema=tabs[0].schema, location=f'{L}/{name}', properties=props)
    for x in tabs: t.append(x)
def vecs(a): return pa.ListArray.from_arrays(pa.array(np.arange(0, a.size + 1, a.shape[1], dtype=np.int32)), pa.array(a.reshape(-1)))
r = np.random.default_rng(1)
# Small vectors with nulls, zeros, equal ones and other lengths in a column of their own.
m = 3000
def lst(k, bad=False):
    out = []
    for i in range(m):
        q = r.random()
        if q < .05: out.append(None)
        elif q < .1: out.append([0.0] * k)
        elif bad and q < .5: out.append([float(x) for x in r.integers(-4, 5, int(r.integers(0, 6)))])
        else: out.append([float(x) for x in np.float32(r.normal(size=k) * 10)])
    return out
s = pa.table({'id': pa.array(range(m), pa.int64()), 'g': pa.array([int(x) for x in r.integers(0, 5, m)], pa.int32()),
  'a': pa.array(lst(5), pa.list_(pa.float32())), 'b': pa.array(lst(5), pa.list_(pa.float64())), 'c': pa.array(lst(19), pa.list_(pa.float32())),
  'odd': pa.array(lst(3, True), pa.list_(pa.float64())), 'i': pa.array([[int(x) for x in r.integers(-9, 9, 5)] for _ in range(m)], pa.list_(pa.int32()))})
table('small', [s.slice(0, 1700), s.slice(1700)])
x = np.load(f'{D}/x.npy', mmap_mode='r')[:n]
k = 100000
table('emb', [pa.table({'id': pa.array(np.arange(i, min(i + k, n))), 'emb': vecs(np.asarray(x[i:i + k])), 'title': pa.array([f'title {j}' for j in range(i, min(i + k, n))])}) for i in range(0, n, k)])
