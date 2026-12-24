# linear_sums.py BIN SEED N: sums of x + 1, 2 * x - 3 and the like in one grouping, against DuckDB: all number types near their limits, nulls, FILTER,
# groups, HAVING. Where one of them says that a number is out of range, iceblood must do
# as it does without the rewrite: DuckDB says so for rows that a FILTER drops, and not for x in sum(x + 1), which it rewrites without a check.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-linear-'); db = duckdb.connect()
TOP = {'t': 127, 's': 32767, 'i': 2**31 - 1, 'l': 2**63 - 1}
for k, n in enumerate([0, 1, 40, 30000]):
    db.execute(f"""COPY (SELECT n, n % 7 g, CASE WHEN n % 5 <> 0 THEN (n * 37 % 200 - 100)::TINYINT END t, CASE WHEN n % 3 <> 0 THEN (n * 7919 % 65000 - 32500)::SMALLINT END s, ((n * 104729 % 2000003 - 1000000) * 2147)::INTEGER i,
        CASE WHEN n % 11 <> 0 THEN (n % 2001 - 1000) * 9223372036854775 END l, (n % 100)::UTINYINT ut, n::UBIGINT ul, n::HUGEINT * 1000000007 h, n / 8.0 d, (n * 13 % 1000)::DECIMAL(9, 2) m, (n % 50)::FLOAT f, 'x' || n % 9 w FROM range({n}) r(n)) TO '{T}/t{k}.parquet'""")
def constant(x):
    if x in TOP and R.random() < .12: return C([TOP[x] // 3, TOP[x] // 50, TOP[x] // 4, TOP[x] // 100])
    return C([0, 1, 1, 2, 3, 5, 7, 10, 90])
def term(x):
    c = lambda: C([str(v := constant(x)), str(v), f'(-{v})', f'{v}::BIGINT', f'{v}::TINYINT' if v < 128 else str(v)])
    e = x
    for _ in range(C([0, 1, 1, 1, 1, 2, 2, 3])): e = C([f'({e} + {c()})', f'({e} + {c()})', f'({c()} + {e})', f'({e} - {c()})', f'({c()} - {e})', f'({e} * {C([1, 2, 3, -1, 0])})', f'(- {e})', f'({e})::BIGINT'])
    return e
def query():
    xs = R.sample(['t', 's', 'i', 'l', 'ut', 'ul', 'h', 'd', 'm', 'f', 'length(w)', 'n + g', 'n * g'], C([1, 1, 1, 2]))
    where = [C(['', '', f' FILTER (WHERE n % {R.randrange(1, 4)} = 0)', ' FILTER (WHERE t > 0)', ' FILTER (WHERE false)']) for _ in range(2)]
    items = []
    for _ in range(R.randrange(2, 14)):
        x = C(xs); items.append(C([f'sum({term(x)})'] * 9 + [f'count({x})', f'max({x})', f'avg({x})', f'sum(DISTINCT {term(x)})', 'count(*)', f'avg({term(x)})', f'min({term(x)})']) + where[R.random() < .1])
    if R.random() < .3: items.append(f'{items[0]} + 1')
    keys = C([[], [], ['g'], ['g', 'n % 2'], ['w'], ['n']])
    text = f'SELECT {", ".join([f"{k} k{i}" for i, k in enumerate(keys)] + [f"{e} a{i}" for i, e in enumerate(items)])} FROM \'{T}/t{C([0, 1, 2, 2, 3, 3, 3])}.parquet\' {C(["", "", "WHERE n % 3 = 1", "WHERE n > 100", "WHERE false"])}'
    if keys: text += ' GROUP BY ' + C([', '.join(keys)] * 6 + [f'ROLLUP ({", ".join(keys)})'])
    if R.random() < .15: text += f' HAVING {C(items)} > 10'
    if keys and R.random() < .2: text += f' ORDER BY {C(["k0", "a0", "a1 DESC"])}, {", ".join(str(i + 1) for i in range(len(keys)))} LIMIT {C([1, 5])}'
    if R.random() < .15: text = f'SELECT a{R.randrange(2)} FROM ({text})'
    return text
def same(x, y):
    if x == y: return True
    try: return '.' in x + y + '.' and abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y))) and not (x.lstrip('-').isdigit() and y.lstrip('-').isdigit())
    except ValueError: return False
bad = refused = fired = passed = failed = 0
for _ in range(N):
    q = query(); over = False
    try: want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z').fetchall())
    except (duckdb.OutOfRangeException, duckdb.ConversionException): over = True
    except duckdb.Error: refused += 1; continue
    p = subprocess.run([BIN, *C([[], ['--workers', '1']]), f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z'], capture_output=True, text=True, timeout=120)
    plans = [subprocess.run([BIN, *o, 'explain ' + q], capture_output=True, text=True).stdout.split('time_us')[0] for o in ([], ['--without', 'linear-sums'])]
    fired += plans[0] != plans[1]
    if over or p.returncode:
        plain = subprocess.run([BIN, '--without', 'linear-sums', f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z'], capture_output=True, text=True)
        rows = lambda r: (r.returncode, r.returncode and r.stderr, sorted(x for x in r.stdout.split('\n') if 'time_us=' not in x))
        if rows(p) != rows(plain): bad += 1; print('BAD, not as without', q, p.stderr[:200], plain.stderr[:200])
        passed += over; failed += p.returncode != 0
        continue
    got = sorted(g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    if p.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q, p.stderr[:300], [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:3], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB, {passed} out of range there and {failed} here, {fired} rewritten')
