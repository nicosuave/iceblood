# mix.py BIN LAKE SEED N: vectors in files written in many ways (page sizes that cut rows, both page versions, dictionaries,
# split bytes, indexes), with nulls, empty lists, nulls inside and other lengths. Random queries against DuckDB.
import sys, subprocess, csv, io, os, glob, random, shutil, duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
B, L, S, N = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]); R = random.Random(S)
name = f'mix{S}'; D = f'{L}/{name}'; shutil.rmtree(D, ignore_errors=True); os.makedirs(D + '/in')
K = R.choice([1, 3, 8, 37, 100]); few = R.random() < .4
def el(): return float(R.randint(-3, 3)) if few else float(np.float32(R.gauss(0, 5)))
def lst(bad):
    q = R.random()
    if q < .1: return None
    if bad and q < .15: return []
    if bad and q < .2: return [el() for _ in range(K + 1)]
    if bad and q < .25: return [None if R.random() < .3 else el() for _ in range(K)]
    return [el() for _ in range(K)]
def tab(n, at, bad): 
    odd = [lst(True) for _ in range(n)]
    ok = [x is None or (len(x) == K and None not in x) for x in odd]
    return pa.table({'id': pa.array(range(at, at + n), pa.int64()), 'ok': pa.array(ok), 'f': pa.array([lst(False) for _ in range(n)], pa.list_(pa.float32())), 'd': pa.array([lst(False) for _ in range(n)], pa.list_(pa.float64())),
      'odd': pa.array(odd, pa.list_(pa.float32())), 's': pa.array([None if R.random() < .1 else {'v': lst(False), 'n': i} for i in range(n)], pa.struct([('v', pa.list_(pa.float32())), ('n', pa.int32())]))})
files, at, tabs = [], 0, []
for i in range(R.randint(1, 4)):
    n = R.choice([1, 70, 900, 5000]) if K < 50 else R.choice([1, 70, 900]); t = tab(n, at, True); at += n; tabs.append(t); f = f'{D}/in/{i}.parquet'; files.append(f)
    split = R.random() < .3
    pq.write_table(t, f, row_group_size=R.choice([n, max(1, n // 3)]), data_page_size=R.choice([64, 1000, 10000, 1 << 20]), write_batch_size=R.choice([7, 64, 1024]), data_page_version=R.choice(['1.0', '2.0']),
      use_dictionary=False if split else R.random() < .6, dictionary_pagesize_limit=R.choice([100, 1 << 20]), compression=R.choice(['none', 'zstd', 'snappy']), write_page_index=R.random() < .5,
      **({'column_encoding': {c: 'BYTE_STREAM_SPLIT' for c in ['f.list.element', 'd.list.element', 'odd.list.element', 's.v.list.element']}} if split else {}))
cat = SqlCatalog('x', uri='sqlite:///:memory:', warehouse=L); cat.create_namespace('n')
t = cat.create_table(f'n.{name}', schema=tabs[0].schema, location=D); t.add_files(files)
if R.random() < .4: t.delete(f'id < {R.randint(0, at)} and id > {R.randint(0, at)}')
whole = pa.concat_tables(tabs); keep = set(t.scan(selected_fields=('id',)).to_arrow()['id'].to_pylist())
c = duckdb.connect(); mem = whole.filter(pa.array([i in keep for i in whole['id'].to_pylist()])); c.sql(f'create table {name} as from mem')
def vec(): return '[' + ', '.join(repr(el()) for _ in range(K)) + ']::double[]'
OPS = ['<->', '<=>']; F = ['inner_product', 'negative_inner_product', 'cosine_similarity', 'distance']
def query():
    col = R.choice(['f', 'd', 'odd', 's.v']); v = vec(); w = ['ok'] if col == 'odd' else []
    if R.random() < .4: w.append(R.choice([f'id > {R.randint(0, at)}', f'id % {R.randint(2, 40)} = 1', f'id between {R.randint(0, at)} and {R.randint(0, at)}', f'{col} is not null', f'{col} is null']))
    e = f'({col}::double[] {R.choice(OPS)} {v})' if R.random() < .5 else f'list_{R.choice(F)}({col}::double[], {v})'
    if R.random() < .3: w.append(f'{e} < {R.uniform(-5, 60):.2f}')
    e2 = f'({col}::double[] <-> {vec()})'
    if R.random() < .15: w.append(f'{e2} > 1')
    if R.random() < .15: e = f'({e} + {e2})'
    w = ' where ' + ' and '.join(w) if w else ''
    q = R.random()
    if q < .5: return f'select id, {e} as x from {name}{w} order by x {R.choice(["", "desc"])} nulls last, id limit {R.randint(1, 40)}'
    if q < .7: return f'select count(*), count({e}), min({e}), max({e}), sum({e}) from {name}{w}'
    if q < .8: return f'select id, {e}, len({col}) from {name}{w} order by id limit 200'
    return f'select id, 1 - {e} + id from {name}{w} order by id limit 5000'
def val(s): return None if s in ('', 'NULL') else float(s)
def same(a, b):
    if a is None or b is None: return a is b
    return a == b or (a != a and b != b) or abs(a - b) <= 1e-7 * max(1, abs(a), abs(b))
bad = 0
for i in range(N):
    q = query(); p = subprocess.run([B, '--warehouse', L, q], capture_output=True, text=True)
    want = [tuple(None if x is None else float(x) for x in r) for r in c.sql(q).fetchall()]
    if p.returncode: bad += 1; print('ERROR', q[:200], p.stderr[-300:]); continue
    got = [tuple(val(x) for x in r) for r in list(csv.reader(io.StringIO(p.stdout)))[1:]]
    if len(got) != len(want) or not all(same(x, y) for g, w in zip(got, want) for x, y in zip(g, w)): bad += 1; print('DIFF', q[:300], got[:3], want[:3])
# Rows whose vectors are of other lengths fail the query, unless a filter drops them.
if not all(mem['ok'].to_pylist()):
    p = subprocess.run([B, '--warehouse', L, f'select sum(odd <-> {vec()}) from {name}'], capture_output=True, text=True)
    if p.returncode == 0: bad += 1; print('NO ERROR', p.stdout)
print(N, 'queries,', bad, 'bad, K', K, 'files', len(files))
if not bad: shutil.rmtree(D)
