# sliding.py BIN SEED N: window calls over frames that move along with the row, short and long, in one and in many partitions, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
home = tempfile.mkdtemp()
FILES = []
for n, k in ((0, 3), (1, 3), (300, 4), (20000, 6), (140000, 3)):
    path = os.path.join(home, f't{n}.parquet')
    c = lambda s, m, p: f'case when hash(i * 3 + {s}) % 100 < {p} then null else (hash(i + {s}) % {m})::bigint end'
    # Halves and quarters add up exactly in any order. z has long stretches of nulls, big sums past 64 bits.
    db.execute(f"""copy (select i::bigint i, {c(1, k, 5)} g, {c(2, 50, 10)} x, (({c(3, 4000, 10)} - 2000) / 4)::double f, ({c(4, 90, 10)} / 4)::decimal(9, 2) m, date '2024-01-30' + ({c(5, 90, 10)})::int d,
        case when i // 700 % 3 = 1 then null else hash(i) % 90 end::bigint z, ((hash(i) % 7)::bigint - 3) * 3000000000000000000 big, case when hash(i) % 50 = 0 then 'inf'::double else (hash(i) % 9)::double - 4.5 end e, 'v' || {c(6, 60, 10)} s,
        i::bigint // 3 r from range({n}) r(i)) to '{path}' (row_group_size 20000)""")
    FILES.append(f"'{path}'")


def edges():
    n = lambda: R.choice([0, 1, 2, 5, 63, 64, 100, 700, 5000])
    a, b = R.choice([(f'{n()} preceding', 'current row'), (f'{n()} preceding', f'{n()} following'), ('current row', f'{n()} following'), ('unbounded preceding', f'{n()} preceding'), (f'{n()} preceding', 'unbounded following'), ('unbounded preceding', 'current row')])
    if R.random() < 0.15:
        x = n()
        a, b = R.choice([(f'{x + 3} preceding', f'{x} preceding'), (f'{x} following', f'{x + 70} following')])
    return a, b


def call():
    a, b = edges()
    part = R.choice(['', '', 'partition by g ', 'partition by g, x '])
    unit = R.choice(['rows', 'rows', 'rows', 'range', 'groups'])
    order = R.choice(['i', 'i desc', 'z desc nulls last, i', 'f, i']) if unit == 'rows' else R.choice(['r', 'r desc', 'i']) if unit == 'range' else R.choice(['r', 'x, r', 'z'])
    what = R.choice(['sum(x)', 'avg(x)', 'count(x)', 'count(*)', 'sum(f)', 'avg(f)', 'min(f)', 'max(f)', 'min(x)', 'max(z)', 'sum(z)', 'avg(z)', 'min(z)', 'sum(m)', 'avg(m)', 'max(m)', 'min(d)', 'max(d)', 'max(s)', 'sum(big)', 'min(e)', 'max(e)',
        'avg(d)', 'bit_xor(i)', 'first_value(i)', 'last_value(i)', 'nth_value(i, 3)', 'sum(x) filter (where b)', 'max(distinct x)', 'stddev(x)', 'stddev(m)', 'var_pop(z)', 'var_samp(i)', 'stddev_pop(big)', 'bool_or(x > 48)'])
    if unit != 'rows' and what in ('first_value(i)', 'last_value(i)', 'nth_value(i, 3)'): what = 'sum(z)'
    if ' filter ' in what: what = 'sum(x) filter (where x > 9)'
    if R.random() < 0.12:
        return f"{R.choice(['row_number()', 'lag(x, 3)', 'lead(s, 2)', 'ntile(7)', 'percent_rank()', 'cume_dist()', 'rank()', 'dense_rank()'])} over ({part}order by i)"
    ex = R.choice([' exclude current row', ' exclude ties']) if R.random() < 0.08 else ''
    return f'{what} over ({part}order by {order} {unit} between {a} and {b}{ex})'


def query():
    f = R.choice(FILES + FILES[3:] * 2)
    calls = [call() for _ in range(R.choice([1, 1, 1, 2]))]
    if R.random() < 0.3: calls.append(calls[0].replace('sum(', 'avg(').replace('min(', 'max('))
    return f"select i, {', '.join(f'{c} c{k}' for k, c in enumerate(calls))} from {f} qualify i % {R.choice([1, 7, 50])} = 0"


def shown(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    if isinstance(v, bool): return str(v).lower()
    try: x = float(v)
    except (TypeError, ValueError): return str(v).lower().split('.')[0]
    return '%.8g' % x


def same(x, y):
    # Variances may round up in the last digit shown and down in the other engine.
    try: return x == y or abs(float(x) - float(y)) <= 1.1e-7 * abs(float(y))
    except ValueError: return False


ok = bad = skipped = refused = 0
for _ in range(N):
    q = query()
    try: want = {r[0]: [shown(v) for v in r] for r in db.execute(q).fetchall()}
    except duckdb.Error: skipped += 1; continue
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    if 'supported' in p.stderr or "doesn't take" in p.stderr: refused += 1; continue
    got = {int(r[0]): [shown(v) for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if r}
    if p.returncode or got.keys() != want.keys() or not all(all(map(same, got[k], want[k])) for k in want):
        bad += 1
        print('BAD', q.replace(home, ''), p.stderr[:900], len(got), len(want), next(((got.get(k), want[k]) for k in want if got.get(k) != want[k]), ''), flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'not supported', refused)
sys.exit(bad > 0 or skipped + refused > N / 2)
