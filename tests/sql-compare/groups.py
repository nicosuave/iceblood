# groups.py BIN SEED N: joined tables grouped by keys computed from one of them, and HAVING of all kinds, against DuckDB.
from place import TESTS
import csv, io, os, random, re, subprocess, sys, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
for t in ('t1', 't2', 't3', 't5'):
    db.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")


def key(a):
    return R.choice([f'{a}.k', f'{a}.g', f'{a}.s', f'{a}.id', f'{a}.d', f'{a}.id//7', f'upper({a}.s)', f'substring({a}.s, 1, 1)', f"{a}.s || {a}.g", f'year({a}.d)', f"date_trunc('month', {a}.d)",
                     f'coalesce({a}.g, -1)', f"case when {a}.b then 'yes' when not {a}.b then 'no' end", f'{a}.k is null', f'{a}.m', f"{a}.s = 'ab'", f'length({a}.s)'])


def value(a):
    c = R.choice(['id', 'k', 'g', 'm', 'm', 'x', 'd'])
    k = R.choice(['min', 'max', 'count', 'count(distinct'] if c == 'd' else ['sum', 'sum', 'min', 'max', 'count', 'avg', 'count(distinct'])
    q = f'{k} {a}.{c})' if k.endswith('distinct') else f'{k}({a}.{c})'
    if R.random() < 0.15: q += f' filter (where {a}.g > 0)'
    return q, c, k


def limit(c, k):
    if k.startswith('count'): return str(R.choice([0, 1, 1, 2, 3, 10, 40]))
    if c == 'd': return f"date '2023-1{R.randrange(3)}-{R.randrange(10, 28)}'"
    return str(R.choice([0, 1, 5, 20, 100, 1000, 20000, '12.5', '-3.25']))


def query():
    t, u = R.choice(['t3', 't5', 't1']), R.choice(['t1', 't2', 't1', 't3'])
    on = R.choice(['a.id = b.id', 'a.k = b.id', 'a.g = b.id', 'a.k = b.k and a.g = b.g']) if u != 't3' else 'a.id = b.id'
    src = R.choice([f'{t} a', f'{t} a join {u} b on {on}', f'{t} a join {u} b on {on}', f'{t} a left join {u} b on {on}', f'{t} a join {u} b on {on} join t2 c on c.id = b.g'])
    sides = ['a'] + (['b'] * 3 if ' b ' in src else []) + (['c'] * 2 if ' c ' in src else [])
    keys = [key(R.choice(sides)) for _ in range(R.randrange(0 if R.random() < 0.1 else 1, 4))]
    vals = [value(R.choice(sides)) for _ in range(R.randrange(1, 4))]
    conds = []
    for q, c, k in R.sample(vals, R.randrange(0, len(vals) + 1)) + ([('count(*)', 'id', 'count')] if R.random() < 0.4 else []):
        op, v = R.choice(['>', '>=', '<', '<=', '=', '<>']), limit(c, k)
        conds.append(R.choice([f'{q} {op} {v}', f'{v} {op} {q}', f'{q} between {v} and {limit(c, k)}', f'{q} is not null']))
    where = R.choice(['', '', f' where a.id % 3 = {R.randrange(3)}', ' where a.k < 50', ' where a.id < 0'])
    having = f" having {R.choice([' and ', ' and ', ' and ', ' or ']).join(conds)}" if conds else ''
    by = f' group by {", ".join(keys)}' if keys else ''
    return f'select {", ".join(keys + [v[0] for v in vals])} from {src}{where}{by}{having}'


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v.lower() if v in ('True', 'False') else v


ok = bad = skipped = 0
for _ in range(N):
    q = query()
    try: want = sorted([plain(v) for v in x] for x in db.execute(q).fetchall())
    except duckdb.Error as e: skipped += 1; continue
    p = subprocess.run([BIN, *os.environ.get('OPTS', '').split(), '--warehouse', f'{TESTS}/fuzz/lake', q], capture_output=True, text=True)
    got = sorted([plain(v) for v in x] or ['NULL'] for x in list(csv.reader(io.StringIO(p.stdout)))[1:])
    if p.returncode or got != want:
        bad += 1
        print('BAD', q, p.stderr[-200:], [x for x in got if x not in want][:2], [x for x in want if x not in got][:2], len(got), len(want), flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped)
sys.exit(bad > 0)
