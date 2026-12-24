# real_keys.py BIN SEED N: DOUBLE and computed keys in GROUP BY, joins, DISTINCT and count(DISTINCT), and casts from DOUBLE to integers and decimals, against DuckDB.
import csv, decimal, io, os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
decimal.getcontext().prec = 60
db = duckdb.connect()
home = tempfile.mkdtemp()
FILES = []
for n, k in ((0, 3), (300, 7), (30000, 900), (200000, 40000)):
    path = os.path.join(home, f't{n}.parquet')
    c = lambda s, m, p: f'case when hash(i * 3 + {s}) % 100 < {p} then null else (hash(i + {s}) % {m})::bigint end'
    # w: whole numbers, h: halves and quarters, r: any, e: very large, very small, negative.
    db.execute(f"""copy (select i::bigint i, {c(1, k, 5)} k, ({c(1, k, 5)})::double w, ({c(2, 200, 10)} - 100) / 4 h, ({c(3, 1000000, 10)} - 500000) / 7919 r,
        (case hash(i) % 40 when 0 then 1e15 when 1 then -3e15 when 2 then 2251799813685247.5 when 3 then -2251799813685248.5 when 4 then 1e18 when 5 then 0.49999999999999994 when 6 then -0.0 when 7 then 4503599627370497.0
        when 8 then 1e-300 else ({c(4, 100, 0)} - 50) / 2 end)::double e from range({n}) r(i)) to '{path}' (row_group_size 20000)""")
    FILES.append(f"'{path}'")


def value():
    x = R.choice(['w', 'h', 'r', 'e', 'k / 10', 'k / 50', 'w * 1024', 'h + w'])
    return R.choice([x, x, f'floor({x})', f'round({x}, 1)', f'floor({x} / 5)::int' if 'e' != x else 'h', f'({x})::bigint', f'({x})::decimal({R.choice(["18, 2", "20, 1", "38, 0", "30, 3"])})', f'({x} / 1e6)::smallint' if x != 'e' else 'w', 'k * 1000000007', f'try_cast({x} as int)'])


def query():
    f, v = R.choice(FILES + FILES[2:]), value()
    kind = R.randrange(7)
    if kind == 0: return f'select {v} a, count(*), sum(i) from {f} group by 1'
    if kind == 1: return f'select {v} a, {value()} b, count(*) from {f} group by 1, 2'
    if kind == 2: return f'select count(distinct {v}), count({value()}), min({v}), max({v}) from {f}'
    if kind == 3: return f'select k % 5, count(distinct {v}), max({value()}) from {f} group by 1'
    if kind == 4: return f'select count(*), sum(a.i) from {f} a join (select distinct {v} b from {R.choice(FILES[:3])}) b on {R.choice([v, value()])} = b.b'
    if kind == 5: return f'select distinct {v} a from {f}'
    return f'select i, {v} a, {value()} b from {f} where i % {R.choice([7, 50])} = 0'


def shown(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    try: x = decimal.Decimal(str(v))
    except decimal.InvalidOperation: return str(v)
    return '0' if x == 0 else str(x.normalize())


ok = bad = skipped = refused = 0
for _ in range(N):
    q = query()
    try: want = sorted([shown(v) for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error: want = None
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    if 'supported' in p.stderr or "doesn't take" in p.stderr: refused += 1; continue
    if want is None: skipped += 1; continue
    got = sorted([shown(v) for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if r)
    if p.returncode or got != want:
        bad += 1
        print('BAD', q.replace(home, ''), p.stderr[-300:], len(got), len(want), next(((a, b) for a, b in zip(got, want) if a != b), ''), flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'not supported', refused)
sys.exit(bad > 0 or skipped + refused > N / 2)
