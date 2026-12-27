# spilled_keys.py BIN SEED N: joins with a column on one side and a value made of the other side's columns on the other, whose build side goes to disk,
# against DuckDB. Such a build side is split by that column while it is written. 300,000 rows; keys of several types, with nulls and repeats.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice
T = tempfile.TemporaryDirectory(prefix='iceblood-keys-')
db = duckdb.connect()
db.execute(f"set threads = 4; set temp_directory = '{T.name}/duckdb'")
db.execute(f"""copy (select i, case when i % 11 = 0 then null else i * 3 % 300000 end::int n, (i % 200000)::double / 4 d, (i % 250000)::decimal(12, 2) / 4 c, 'key ' || i % 280000 t,
    date '2000-01-01' + (i % 270000)::int as on_day, case when i % 5 = 0 then 7 else i end skew, repeat('wide ', 1 + (hash(i, 1) % 9)::int) || i pad, (hash(i, 2) % 1000)::int v
    from range(300000) r(i) order by hash(i, {SEED})) to '{T.name}/t.parquet'""")
FILE = f"'{T.name}/t.parquet'"
KEYS = ['x.i = y.i + 1', 'x.n = y.i - 5', 'x.i = y.n * 2', 'x.n = y.n + y.v - y.v', 'x.d = y.i / 4', 'x.i = y.d * 4', 'x.c = y.d + 1', 'x.i = y.c * 4', "x.t = 'key ' || y.i + 3", "x.t = replace(y.t, '9', '8')",
        "x.on_day = y.on_day + 1", 'x.skew = y.i + 1', 'x.i = y.skew + 2', 'x.i = coalesce(y.n, 9)']

bad = split = 0
for _ in range(N):
    on = ' and '.join([C(KEYS)] + R.sample(['x.pad <> y.pad', 'x.v >= y.v', 'x.v = y.v', 'x.n = y.n', 'x.i % 7 = y.i % 7'], C([0, 1, 1, 2])))
    # Rows with one key on both sides would give too many pairs.
    if 'skew' in on: on += ' and x.v + y.v < 900'
    how = C(['join', 'join', 'left join', 'full join'])
    what = C(['count(*), sum(x.i), sum(y.v), max(x.pad), min(y.pad)', 'count(*), sum(length(x.pad)), sum(length(y.pad)), count(distinct y.t)', 'count(*), count(y.n), sum(x.v * y.v)'])
    if R.random() < .2: q = f"select count(*), sum(x.i), max(x.pad) from T x where {C(['', 'not '])}exists (select 1 from T y where {on})"
    elif R.random() < .3: q = f"select count(*), sum(a), max(p) from (select x.t, sum(y.i) a, max(y.pad) p from T x {how} T y on {on} group by x.t)"
    elif R.random() < .3: q = f"select count(*), sum(x.i), sum(z.v), max(z.pad) from T x join T y on {on} join T z on z.i = y.i + x.v"
    else: q = f"select {what} from T x {how} T y on {on}"
    opts = ['--memory', C(['30', '45', '80']), '--workers', C(['1', '2', '4'])]
    said = q.replace('T ', FILE + ' ')
    want = [str(v) if v is not None else 'NULL' for v in db.execute(said).fetchone()]
    r = subprocess.run([BIN, '--no-init', *opts, 'explain analyze ' + said], capture_output=True, text=True)
    split += 'written to temporary files' in r.stdout
    r = subprocess.run([BIN, '--no-init', *opts, said], capture_output=True, text=True)
    got = (list(csv.reader(io.StringIO(r.stdout)))[1:] or [[]])[0]
    if r.returncode or got != want: bad += 1; print('BAD', opts, q, r.stderr[:300], got, want, flush=True)
print(f'{SEED}: {N} queries, {bad} bad, {split} spilled')
sys.exit(bad > 0)
