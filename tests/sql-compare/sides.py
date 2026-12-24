# sides.py BIN SEED N: UNION ALLs whose sides each end in a grouping over joins, as TPC-DS Q5, Q33, Q60 and Q80 have
# them, with the sides run together and with `--without together`. Against DuckDB, over the tables of mk.py.
from place import TESTS
import csv, io, random, re, subprocess, sys, threading, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
TABLES = ['t1', 't2', 't3', 't5']
for t in TABLES: db.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
AGGS = ['count(*)', 'sum(a.m)', 'min(a.id)', 'max(b.id)', 'count(b.g)', 'sum(0)', 'sum(a.id)', 'count(distinct a.g)', 'max(a.m)', 'sum(1)', 'min(b.s)']


def side(kinds, keys, number):
    """One side: a grouping of a join, now and then of another union, of a window's rows or of no table at all."""
    t, u, w = R.choice(TABLES), R.choice(TABLES), R.choice(TABLES)
    how = R.choice(['join', 'join', 'join', 'left join', 'semi'])
    first = t
    if R.random() < 0.2: first = f'(select id, g, k, m, s from {t} union all select id, g, k, m, s from {w})'
    if how == 'semi': src = f'{first} a join {u} b on a.{R.choice("kg")} = b.id where a.g in (select g from {w} where id < {R.randrange(1, 60)})'
    else: src = f'{first} a {how} {u} b on a.{R.choice(["k", "g", "id"])} = b.id where true'
    if R.random() < 0.4: src = src.replace(' where', f' {R.choice(["join", "left join"])} {w} c on c.id = {R.choice("ab")}.g where', 1)
    if R.random() < 0.6: src += R.choice([f' and a.id % {R.randrange(2, 5)} = 0', f' and b.g > {R.randrange(4)}', f' and a.id < {R.randrange(1, 60)}', ' and a.id < 0', f' and b.id = {R.randrange(1, 40)}'])
    key = {0: '', 1: 'a.g % 5', 2: 'b.s'}[keys]
    aggs = ', '.join(f'{k} v{i}' for i, k in enumerate(kinds(i) for i in range(3)))
    out = f"select {number} n, {(key + ' y, ') if key else ''}{aggs} from {src}" + (f' group by {key}' if key else '')
    if key and R.random() < 0.3: out += f' having count(*) > {R.randrange(3)}'
    return out


def query():
    keys = R.choice([0, 1, 1, 1, 2, 2])
    # All sides give numbers in the same columns, but not from the same aggregate.
    numbers = [a for a in AGGS if 'b.s' not in a]
    body = ' union all '.join(side(lambda i: R.choice(numbers), keys, n) for n in range(R.randrange(2, 5)))
    y = 'y, ' if keys else ''
    shape = R.random()
    if shape < 0.4: return body
    if shape < 0.7: return f'select {y}sum(v0), count(v1), max(v2) from ({body}) q' + (' group by y' if keys else '')
    if shape < 0.85 and keys: return f'select n, y, sum(v0), sum(v1) from ({body}) q group by rollup (n, y)'
    return f'select q.n, {y}v0, v1, z.s from ({body}) q left join t1 z on z.id = q.v0'


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


ok = bad = skipped = empty = 0
for _ in range(N):
    q = query()
    late = threading.Timer(0.5, db.interrupt)
    late.start()
    try: want = sorted([plain(v) for v in x] for x in db.execute(q).fetchall())
    except duckdb.InterruptException: skipped += 1; continue
    except duckdb.Error as e: skipped += 1; print('DuckDB refuses', q, str(e)[:200]); continue
    finally: late.cancel()
    empty += not want
    for more in ([], ['--without', 'together']):
        p = subprocess.run([BIN, *more, '--folder', f'{TESTS}/fuzz/lake', q], capture_output=True, text=True)
        got = sorted([plain(v) for v in x] for x in list(csv.reader(io.StringIO(p.stdout)))[1:])
        if p.returncode or got != want:
            bad += 1
            print('BAD', more, q, p.stderr[-200:], got[:5], want[:5], flush=True)
        else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'without rows', empty)
sys.exit(bad > 0)
