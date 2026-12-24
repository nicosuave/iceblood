"""random_keys.py ICEBLOOD SEED N: random small-to-large joins whose keys reach the large side's scan, against DuckDB.

Null-safe and plain equalities, set operations, and ANY, ALL and EXISTS with one inequality, between small tables with and
without nulls, NaNs and rows, and a table of 12 files sorted by its keys, some of them null. Each query also runs with
`--without keys`. Prints the queries whose answers differ and exits with an error if any do. Needs duckdb and numpy.
"""
import os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)
D = tempfile.mkdtemp(prefix='iceblood-keys-')
db = duckdb.connect()
os.makedirs(f'{D}/big')
# The columns: a whole number, a date, a text, a real number and a decimal, all rising with the row.
COLS = """CASE WHEN {n} THEN NULL ELSE i END::BIGINT AS i, CASE WHEN {n} THEN NULL ELSE DATE '2024-01-01' + i::INT END AS d,
    CASE WHEN {n} THEN NULL ELSE 'k' || lpad(i::VARCHAR, 6, '0') END AS s, CASE WHEN {n} THEN NULL WHEN {x} THEN 'nan'::DOUBLE ELSE i / 4 END::DOUBLE AS f,
    CASE WHEN {n} THEN NULL ELSE i / 10 END::DECIMAL(12, 2) AS p, i % 7 AS v"""
for k in range(12):
    cols = COLS.format(n='i % 97 = 5' if k % 4 == 1 else 'false', x='i % 89 = 7' if k % 5 == 2 else 'false')
    db.execute(f"COPY (SELECT {cols} FROM range({k * 500}, {k * 500 + 500}) t(i)) TO '{D}/big/{k:02}.parquet' (ROW_GROUP_SIZE 2048)")
SMALL = []
for k in range(8):
    at, n = R.choice([0, 700, 2900, 5990]), R.choice([0, 1, 2, 3, 20])
    keys = ' UNION ALL '.join(f'SELECT {at + R.randrange(60)} + {R.choice([0, 0, 0, 2000])} AS i' for _ in range(n)) or 'SELECT 1 AS i WHERE false'
    cols = COLS.format(n=R.choice(['false', 'false', 'i % 3 = 0']), x=R.choice(['false', 'false', 'i % 5 = 0']))
    db.execute(f"COPY (SELECT {cols} FROM ({keys})) TO '{D}/t{k}.parquet'")
    SMALL.append(f"'{D}/t{k}.parquet'")
BIG = f"'{D}/big/*.parquet'"
SUM = 'count(*), sum(b.v), min(b.i), max(b.i)'


def query():
    t, c = R.choice(SMALL), R.choice('iidsfp')
    eq = R.choice(['=', 'IS NOT DISTINCT FROM', 'IS NOT DISTINCT FROM'])
    on = f'b.{c} {eq} t.{c}' + R.choice(['', '', f' AND b.v {R.choice(["=", "IS NOT DISTINCT FROM", "<"])} t.v'])
    op = R.choice(['<', '<=', '>', '>=', '=', '<>'])
    big, small = f'{BIG} b', f'{t} t'
    where = R.choice(['', '', f' WHERE {c} IS NOT NULL', ' WHERE v < 4', ' WHERE v > 50'])
    few = f'SELECT {c} FROM {t}{where}'
    pick = f'{c}, v' if R.random() < .3 else c
    sides = [f'SELECT {pick} FROM {t}{where}', f'SELECT {pick} FROM {BIG}']
    if R.random() < .5:
        sides.reverse()
    return R.choice([
        f'SELECT {SUM} FROM {big} JOIN {small} ON {on}',
        f'SELECT {SUM} FROM {small} LEFT JOIN {big} ON {on}',
        f'SELECT {SUM} FROM {big} LEFT JOIN {small} ON {on}',
        f'SELECT {SUM}, count(u.i) FROM {small} JOIN {big} ON {on} LEFT JOIN {BIG} u ON u.{c} IS NOT DISTINCT FROM b.{c}',
        f'SELECT {SUM} FROM {R.choice(SMALL)} l LEFT JOIN {small} ON t.{c} {R.choice(["=", eq])} l.{c}{R.choice(["", " AND t.v > 2"])} LEFT JOIN {big} ON {on}',
        f'SELECT {SUM} FROM {big} WHERE {R.choice(["", "NOT "])}EXISTS (SELECT 1 FROM {small} WHERE {on})',
        f'SELECT count(*) FROM {small} WHERE {R.choice(["", "NOT "])}EXISTS (SELECT 1 FROM {big} WHERE {on})',
        f'SELECT count(*), min({c}), max({c}) FROM ({sides[0]} {R.choice(["INTERSECT", "EXCEPT", "INTERSECT ALL", "EXCEPT ALL"])} {sides[1]})',
        f'SELECT count(*), min({c}), max({c}) FROM ({sides[0]} {R.choice(["INTERSECT", "EXCEPT"])} {sides[1]})',
        f'SELECT {SUM} FROM {big} WHERE {R.choice(["", "", "NOT "])}(b.{c} {op} {R.choice(["ANY", "ALL"])} ({few}))',
        f'SELECT {SUM} FROM {big} WHERE {R.choice(["", "NOT "])}EXISTS (SELECT 1 FROM {small} WHERE b.{c} {op} t.{c})',
        f'SELECT {SUM}, count(b.i {op} ALL (SELECT i FROM {t}{where})) FROM {big}',
    ])


def cell(x):
    if x in (None, '', 'NULL'):
        return None
    try:
        return round(float(x), 6)
    except (TypeError, ValueError):
        return str(x)


def ours(sql, more=()):
    r = subprocess.run([BIN, '--no-init', *more, sql], capture_output=True, text=True)
    return [str(cell(x)) for x in r.stdout.strip().splitlines()[1].split(',')] if r.returncode == 0 else r.stderr.strip()[:300]


todo, refused = [], 0
while len(todo) < N:
    sql = query()
    try:
        todo.append((sql, [str(cell(x)) for x in db.execute(sql).fetchone()]))
    except duckdb.Error:
        refused += 1
        if refused > N:
            sys.exit('DuckDB refuses most queries')
with ThreadPoolExecutor(4) as pool:
    got = list(pool.map(lambda x: (ours(x[0]), ours(x[0], ['--without', 'keys'])), todo))
bad = 0
for (sql, want), (a, b) in zip(todo, got):
    if a != want or b != want:
        bad += 1
        print(f'BAD {sql.replace(D + "/", "")}\n  {a}\n  {b} without keys\n  {want} DuckDB')
print(f'{SEED}: {N} queries, {refused} refused by DuckDB, {bad} bad')
sys.exit(bad > 0)
