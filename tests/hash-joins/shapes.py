"""shapes.py ICEBLOOD: joins whose intermediate results outgrow the answer, beside DuckDB, on local files.

Cycles (worst-case optimal joins), chains whose selective end is far from the big table (predicate transfer), self-joins
that only ask which keys exist, joins on either of two keys, many rows a key, and several payload widths. Prints ms, best of
3 in one process with 4 threads, and exits with an error when an answer differs. A query is given up after 60 seconds.
Needs pyarrow, numpy and duckdb 2.0.1.
"""
import os, re, subprocess, sys, tempfile, threading, time
import duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq

BIN = os.path.abspath(sys.argv[1])
ONLY = sys.argv[2] if len(sys.argv) > 2 else ''
DIR = os.path.join(tempfile.gettempdir(), 'iceblood-tests', 'join-shapes')


def make():
    os.makedirs(DIR)
    g = np.random.default_rng(1)

    def put(name, **columns):
        pq.write_table(pa.table(columns), f'{DIR}/{name}.parquet', row_group_size=250_000)

    # A graph with a few nodes of very many edges.
    e = np.unique((30_000 * g.random((1_000_000, 2)) ** 3).astype('i8'), axis=0)
    put('e', a=e[:, 0], b=e[:, 1])
    # c1 -> c2 -> c3 -> c4, each link many to many, only c4 has a selective filter.
    n = 2_000_000
    put('c1', x=g.integers(0, 200_000, n), v=g.integers(0, 1000, n))
    put('c2', x=g.integers(0, 200_000, n), y=g.integers(0, 200_000, n))
    put('c3', y=g.integers(0, 200_000, n), z=g.integers(0, 200_000, n))
    put('c4', z=np.arange(200_000), w=g.integers(0, 10_000, 200_000))
    put('sales', o=g.integers(0, 400_000, 4_000_000), h=g.integers(0, 20, 4_000_000), v=g.integers(0, 1000, 4_000_000))
    put('either', i=np.arange(100_000), j=g.permutation(100_000) + 400_000, w=g.integers(0, 10, 100_000))
    wide = {f'p{i}': g.integers(0, 1 << 40, 1_000_000) for i in range(8)}
    put('wide', o=g.permutation(1_000_000), **wide)


SHAPES = [
    ('triangles', 'SELECT count(*) FROM e e1 JOIN e e2 ON e1.b = e2.a JOIN e e3 ON e2.b = e3.a AND e3.b = e1.a'),
    ('chain, filter at the far end', 'SELECT count(*), sum(c1.v) FROM c1 JOIN c2 ON c1.x = c2.x JOIN c3 ON c2.y = c3.y JOIN c4 ON c3.z = c4.z WHERE c4.w = 1'),
    ('chain, filters at both ends', 'SELECT count(*), sum(c1.v) FROM c1 JOIN c2 ON c1.x = c2.x JOIN c3 ON c2.y = c3.y JOIN c4 ON c3.z = c4.z WHERE c4.w = 1 AND c1.v = 1'),
    ('chain, EXISTS all the way', 'SELECT count(*), sum(v) FROM c1 WHERE x IN (SELECT x FROM c2 WHERE y IN (SELECT y FROM c3 WHERE z IN (SELECT z FROM c4 WHERE w = 1)))'),
    ('keys of a self-join with <>', 'SELECT count(*) FROM (SELECT DISTINCT o FROM sales) d WHERE o IN (SELECT a.o FROM sales a, sales b WHERE a.o = b.o AND a.h <> b.h)'),
    ('EXISTS over a self-join with <>', 'SELECT count(*), sum(v) FROM sales a WHERE EXISTS (SELECT 1 FROM sales b WHERE a.o = b.o AND a.h <> b.h)'),
    ('either of two keys', 'SELECT count(*), sum(w) FROM sales s JOIN (SELECT * FROM either WHERE i < 1000) d ON s.o = d.i OR s.o = d.j'),
    ('either of two keys, as two joins', 'SELECT count(*), sum(w) FROM (SELECT w FROM sales s JOIN either d ON s.o = d.i WHERE i < 1000 UNION ALL SELECT w FROM sales s JOIN either d ON s.o = d.j WHERE i < 1000 AND s.o IS DISTINCT FROM d.i)'),
    ('either of two keys, 10 rows', 'SELECT count(*), sum(w) FROM sales s JOIN (SELECT * FROM either WHERE i < 10) d ON s.o = d.i OR s.o = d.j'),
    ('40 million pairs, counted', 'SELECT count(*) FROM sales a JOIN sales b ON a.o = b.o'),
    ('40 million pairs, summed', 'SELECT sum(a.v * b.h) FROM sales a JOIN sales b ON a.o = b.o'),
    ('payload of 1 column', 'SELECT count(*), sum(p0) FROM sales s JOIN wide d ON s.o = d.o'),
    ('payload of 8 columns', 'SELECT count(*), ' + ', '.join(f'sum(p{i})' for i in range(8)) + ' FROM sales s JOIN wide d ON s.o = d.o'),
    ('sum over five tables', 'WITH t AS (SELECT i, i*i*i*i*i AS i5 FROM (SELECT generate_series i FROM generate_series(1,150))), t3 AS (SELECT a.i ai, b.i bi, c.i ci, a.i5 + b.i5 + c.i5 i5 FROM t a, t b, t c WHERE a.i < b.i AND b.i < c.i) SELECT ai, bi, ci, d.i, e.i FROM t3, t d, t e WHERE d.i < e.i AND e.i5 = t3.i5 + d.i5 AND t3.ci < d.i'),
]


def numbers(x):
    return [float(v) for v in re.findall(r'-?\d+(?:\.\d+)?(?:e\+\d+)?', x)]


if not os.path.exists(f'{DIR}/wide.parquet'):
    make()
db = duckdb.connect()
db.execute('SET threads = 4')
tables = [f[:-8] for f in os.listdir(DIR)]
for n in tables:
    db.execute(f"CREATE VIEW {n} AS SELECT * FROM '{DIR}/{n}.parquet'")
bad = 0
print(f'{"ms":36}{"iceblood":>10}{"DuckDB":>10}')
for name, sql in SHAPES:
    if ONLY not in name:
        continue
    named = sql if sql.startswith('WITH ') else re.sub(rf'(FROM|JOIN|,) ({"|".join(tables)})\b(?=( \w+)? ?)', lambda m: f"{m[1]} '{DIR}/{m[2]}.parquet'" + ('' if re.match(r' (?!ON|WHERE|JOIN)\w+', sql[m.end():]) else f' {m[2]}'), sql)
    try:
        r = subprocess.run([BIN, '--no-init', '--repeat', '3', named], capture_output=True, text=True, timeout=60)
        if r.returncode:
            sys.exit(f'{name}: {r.stderr}')
        mine = min(int(x) for x in re.findall(r'time_us=(\d+)', r.stdout + r.stderr)) / 1000
        out = subprocess.run([BIN, '--no-init', named], capture_output=True, text=True).stdout.strip().splitlines()[-1]
    except subprocess.TimeoutExpired:
        mine, out = float('inf'), None
    theirs = []
    timer = threading.Timer(60, db.interrupt)
    timer.start()
    try:
        for _ in range(3):
            t = time.time()
            rows = db.execute(sql).fetchall()
            theirs.append((time.time() - t) * 1000)
    except duckdb.InterruptException:
        rows = None
    timer.cancel()
    differs = out and rows and numbers(out) != [float(x) for x in rows[0]]
    bad += bool(differs)
    print(f'{name:36}{mine:10.0f}{min(theirs, default=float("inf")):10.0f}{f"  DIFFERENT {out} {rows}" if differs else ""}', flush=True)
sys.exit(bad > 0)
