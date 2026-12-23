# positional.py BIN SEED N: POSITIONAL joins of tables, ordered queries, WITH queries and lists, against DuckDB.
from place import TESTS
import csv, io, os, random, re, subprocess, sys, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
LAKE = f'{TESTS}/fuzz/lake'


def side(i):
    n = f's{i}'
    t = f"'{LAKE}/{R.choice(['t1', 't2', 't3'])}.parquet'"
    where = R.choice(['', '', ' where g < 3', ' where id % 3 = 0', " where s <> 'b'"])
    way = R.randrange(6)
    if way == 0: return f'{t} {n}'
    if way == 1: return f'(select id, s, m from {t}{where}) {n}'
    if way == 2: return f'(select id, m from {t}{where} order by {R.choice(["m desc, id", "s, id", "id"])}{R.choice(["", " limit 9", " limit 5 offset 3"])}) {n}'
    if way == 3: return f'{R.choice("pq")} {n}'
    if way == 4: return '(values ' + ', '.join(f'({R.choice(["null", "1", "7", "9"])})' for _ in range(R.randrange(1, 6))) + f') {n}(id)'
    return f'range({R.randrange(12)}) {n}(id)'


def query():
    k = R.choice([2, 2, 3])
    q = f"with p as (select * from '{LAKE}/t1.parquet' where g > 0), q as (select id + 1 id, s from '{LAKE}/t3.parquet') "
    frm = ' positional join '.join(side(i) for i in range(k))
    where = f' where s0.id {R.choice(["=", "<>", "<"])} s1.id' if R.random() < 0.3 else ''
    if R.random() < 0.3: return f"{q}select count(*), {', '.join(f'count(s{i}.id), sum(s{i}.id)' for i in range(k))}, sum(s0.id * s1.id) from {frm}{where}"
    return f'{q}select {R.choice(["*", "s0.id, s1.id"])} from {frm}{where}'


def norm(v):
    if v is None or v in ('NULL', ''): return 'NULL'
    if isinstance(v, bool): return str(v).lower()
    try: return '%.9g' % float(v)
    except (ValueError, TypeError): return re.sub(r'(:\d\d\.\d*?)0+$', r'\1', str(v))


ok = bad = skipped = 0
for _ in range(N):
    q = query()
    try: want = sorted([norm(v) for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error: skipped += 1; continue
    p = subprocess.run([BIN, *os.environ.get('OPTS', '').split(), q], capture_output=True, text=True)
    got = sorted([norm(v) for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:])
    if p.returncode or got != want:
        bad += 1
        print('BAD', q, p.stderr[-200:] if p.returncode else '', [g for g in got if g not in want][:2], [w for w in want if w not in got][:2], len(got), len(want), flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped)
sys.exit(bad > 0)
