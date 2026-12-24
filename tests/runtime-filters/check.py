"""check.py ICEBLOOD [DIR]: the row groups and bytes a big scan reads when equalities with a small input bound it.

Table f has 10 million rows in 100 files of 4 row groups, sorted by `id`; g is a copy with other columns. Small tables hold
the keys. For each shape the answers are compared with DuckDB's and the row groups both scan in f and g are printed.
Exits with an error when an answer differs. Shapes that read more than needed are printed, not failed: see
docs/research/joins.md. Needs pyarrow, numpy and duckdb 2.0.1.
"""
import math, os, re, subprocess, sys, tempfile, time
import duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq

BIN = os.path.abspath(sys.argv[1])
DIR = os.path.abspath(sys.argv[2] if len(sys.argv) > 2 else os.path.join(tempfile.gettempdir(), 'iceblood-tests', 'runtime-filters'))
FILES, ROWS = 100, 100_000
STEP = 1_000_003


def make():
    g = np.random.default_rng(1)
    for name in ('f', 'g'):
        os.makedirs(f'{DIR}/{name}')
        for i in range(FILES):
            n = np.arange(i * ROWS, (i + 1) * ROWS)
            t = pa.table({
                'id': n * STEP, 'n': n, 'a': np.full(ROWS, i % 10), 'b': np.full(ROWS, i // 10), 'r': g.integers(0, 1 << 40, ROWS),
                'c': g.integers(0, 1000, ROWS), 'v': g.integers(0, 1 << 40, ROWS), 's': pa.array([f'key-{x:012d}' for x in n * 7919 % (1 << 40)])})
            pq.write_table(t, f'{DIR}/{name}/{i:03d}.parquet', compression='zstd', row_group_size=ROWS // 4, write_page_index=True, max_rows_per_page=5000)

    def small(name, **columns):
        pq.write_table(pa.table(columns), f'{DIR}/{name}.parquet')

    every = np.arange(0, 100_000)
    small('few', id=np.array([5, 6, 7]) * STEP, n=np.array([5, 6, 7]), w=np.array([1, 2, 3]))
    small('two_ends', id=np.concatenate([every, every + 9_900_000]) * STEP, w=np.zeros(200_000, 'i8'))
    small('pairs', a=np.arange(10), b=np.arange(10))
    small('dense', n=np.arange(0, 5_000_000))
    small('texts', t=pa.array([str(x * STEP) for x in (5, 6, 7)]))


SUM = 'SELECT count(*), sum(f.v) FROM '
# The shape, its query, and how many row groups of f and g hold rows that can matter.
SHAPES = [
    ('three keys', SUM + 'f JOIN few d ON f.id = d.id', 1),
    ('IN', SUM + 'f WHERE id IN (SELECT id FROM few)', 1),
    ('IS NOT DISTINCT FROM', SUM + 'f JOIN few d ON f.id IS NOT DISTINCT FROM d.id', 1),
    ('small EXCEPT big', 'SELECT count(*) FROM (SELECT id FROM few EXCEPT SELECT id FROM f)', 1),
    ('small INTERSECT big', 'SELECT count(*) FROM (SELECT id FROM few INTERSECT SELECT id FROM f)', 1),
    ('small ANTI big', 'SELECT count(*) FROM few d WHERE NOT EXISTS (SELECT 1 FROM f WHERE f.id = d.id)', 1),
    ('small LEFT big', SUM + 'few d LEFT JOIN f ON f.id = d.id', 1),
    ('the other input of the key class', 'SELECT count(*), sum(g.v) FROM few d JOIN f ON f.id = d.id JOIN g ON g.id = f.id', 2),
    ('the right side of a left join', 'SELECT count(*), sum(g.v) FROM few d JOIN (SELECT f.id, g.v FROM f LEFT JOIN g ON g.id = f.id) g ON g.id = d.id', 2),
    ('below a grouping', 'SELECT count(*), sum(q) FROM few d JOIN (SELECT id, sum(v) AS q FROM f GROUP BY id) f ON f.id = d.id', 1),
    ('below a window', 'SELECT count(*), sum(q) FROM few d JOIN (SELECT id, sum(v) OVER (PARTITION BY id) AS q FROM f) f ON f.id = d.id', 1),
    ('below UNION ALL', SUM + 'few d JOIN (SELECT id, v FROM f UNION ALL SELECT id, v FROM g) f ON f.id = d.id', 2),
    ('key plus a constant', SUM + 'f JOIN few d ON f.n = d.n + 1', 1),
    ('text cast to the key type', SUM + 'f JOIN texts d ON f.id = d.t::BIGINT', 1),
    ('key cast to text', SUM + 'f JOIN texts d ON f.id::VARCHAR = d.t', 1),
    ('200,000 keys at two ends', SUM + 'f JOIN two_ends d ON f.id = d.id', 8),
    ('pairs of keys', SUM + 'f JOIN pairs d ON f.a = d.a AND f.b = d.b', 40),
    ('IN over pairs', SUM + 'f WHERE (a, b) IN (SELECT a, b FROM pairs)', 40),
    ('big ANTI a dense range', SUM + 'f WHERE NOT EXISTS (SELECT 1 FROM dense d WHERE d.n = f.n)', 200),
    ('no keys, inner', SUM + 'f JOIN (SELECT id FROM few WHERE w > 100) d ON f.id = d.id', 0),
    ('no keys, IN', SUM + 'f WHERE id IN (SELECT id FROM few WHERE w > 100)', 0),
    ('no keys, two joins', SUM + 'f JOIN g ON g.r = f.r JOIN (SELECT n FROM few WHERE w > 100) d ON f.c = d.n', 0),
    ('IN a limited query', SUM + 'f WHERE id IN (SELECT id FROM few LIMIT 2)', 1),
    ('EXISTS with one inequality', SUM + 'f WHERE EXISTS (SELECT 1 FROM few d WHERE f.n < d.n)', 1),
    ('NOT EXISTS with one inequality', SUM + 'f WHERE NOT EXISTS (SELECT 1 FROM few d WHERE f.n > d.n)', 1),
    ('< ANY', SUM + 'f WHERE n < ANY (SELECT n FROM few)', 1),
    ('< ALL', SUM + 'f WHERE n < ALL (SELECT n FROM few)', 1),
    ('< (SELECT max)', SUM + 'f WHERE n < (SELECT max(n) FROM few)', 1),
    ('first rows of a join', 'SELECT f.id, f.v FROM f JOIN (SELECT DISTINCT a FROM pairs) d ON f.a = d.a ORDER BY f.id DESC LIMIT 5', 1),
    ('first rows of a left join', 'SELECT f.id, f.v, d.b FROM f LEFT JOIN pairs d ON f.a = d.a ORDER BY f.id DESC LIMIT 5', 1),
    ('a filter on c, scattered keys', SUM + "f JOIN (SELECT r FROM g WHERE c = 7) d ON f.r = d.r WHERE f.c = 3", 800),
    ('a filter on c, scattered text keys', SUM + "f JOIN (SELECT s FROM g WHERE c = 7) d ON f.s = d.s WHERE f.c = 3", 800),
]


def cells(x):
    x = 'NULL' if x is None else str(x)
    try:
        return float(x)
    except ValueError:
        return '' if x == 'NULL' else x


def ours(sql):
    for n in ['few', 'two_ends', 'pairs', 'dense', 'texts']:
        sql = re.sub(rf'(FROM|JOIN) {n}\b', rf"\1 '{DIR}/{n}.parquet'", sql)
    sql = re.sub(r'(FROM|JOIN) ([fg])\b(?! ON| WHERE| JOIN| LEFT|\)| GROUP| UNION)', rf"\1 '{DIR}/\2/*.parquet' \2", sql)
    sql = re.sub(r'(FROM|JOIN) ([fg])(?=( ON| WHERE| JOIN| LEFT|\)| GROUP| UNION|$))', rf"\1 '{DIR}/\2/*.parquet' \2", sql)
    t = time.time()
    r = subprocess.run([BIN, '--no-init', sql], capture_output=True, text=True)
    if r.returncode:
        return None, r.stderr.strip().splitlines()[0]
    return r.stdout, (time.time() - t) * 1000


def number(x):
    return int(x.replace(',', ''))


if __name__ == '__main__':
    if not os.path.exists(f'{DIR}/texts.parquet'):
        make()
    db = duckdb.connect()
    db.execute('SET threads = 4')
    for n in ['f', 'g']:
        db.execute(f"CREATE VIEW {n} AS SELECT * FROM read_parquet('{DIR}/{n}/*.parquet')")
    for n in ['few', 'two_ends', 'pairs', 'dense', 'texts']:
        db.execute(f"CREATE VIEW {n} AS SELECT * FROM read_parquet('{DIR}/{n}.parquet')")
    wrong = 0
    print(f'{"row groups scanned":<38}{"needed":>7}{"iceblood":>10}{"DuckDB":>8}{"bytes":>12}{"ms":>7}{"DuckDB":>8}')
    for name, sql, need in SHAPES:
        out, ms = ours(sql)
        t = time.time()
        rows = db.execute(sql).fetchall()
        duck_ms = (time.time() - t) * 1000
        plan = db.execute('EXPLAIN ANALYZE ' + sql).fetchone()[1]
        duck = sum(int(x) for x in re.findall(r'Row Groups Scanned: (\d+) / 400', plan))
        if out is None:
            print(f'{name:<38}{need:>7}{"fails":>10}{duck:>8}   {ms}')
            continue
        mine = [[cells(x) for x in line.split(',')] for line in out.strip().splitlines()[1:]]
        theirs = [[cells(x) for x in row] for row in rows]
        if len(mine) != len(theirs) or any(a != b and not (isinstance(a, float) and isinstance(b, float) and math.isclose(a, b, rel_tol=1e-12)) for p, q in zip(mine, theirs) for a, b in zip(p, q)):
            wrong += 1
            print(f'{name}: {mine} is not {theirs}')
        groups, size = 0, 0.0
        for m in re.finditer(r'of [\d,]+ of 100 files, ([\d,]+) of [\d,]+ row groups, [\d,]+ pages with ([\d.,]+) (\w+)', ours('EXPLAIN ANALYZE ' + sql)[0]):
            groups += number(m[1])
            size += float(m[2].replace(',', '')) * {'bytes': 1e-6, 'KB': 1e-3, 'MB': 1, 'GB': 1e3}[m[3]]
        print(f'{name:<38}{need:>7}{groups:>10}{duck:>8}{size:>9.2f} MB{ms:>7.0f}{duck_ms:>8.0f}', flush=True)
    sys.exit(wrong > 0)
