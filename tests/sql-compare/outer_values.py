# outer_values.py BIN SEED N: min(x, n), max(x, n) and list(DISTINCT x) by group over 100,000 to 1,200,000 rows, rising, falling and shuffled, of
# integers up to the ends of 64 bits, decimals, dates, timestamps and doubles with infinities, NaN and both zeros, with nulls, FILTER,
# HAVING, joins, several in one query and beside other aggregates, by few and many groups, against DuckDB. A list(DISTINCT x) is compared sorted.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
csv.field_size_limit(1 << 30); R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-outer-'); db = duckdb.connect()
for k, (n, groups, at) in enumerate([(1_200_000, 20, 'n'), (500_000, 7, f'{600_000} - n'), (1_100_000, 3000, 'n * 7919 % 1000003'), (300_000, 90_000, 'n * 7919 % 1000003'), (100_000, 2, 'n * 7919 % 1000003'), (20_000, 50, 'n')]):
    db.execute(f"""COPY (SELECT CASE WHEN g % 41 <> 5 THEN g::INTEGER END g, ('g' || g % 30) s, CASE WHEN g % 11 <> 3 THEN v END v, v::INTEGER i, CASE WHEN n % 3 <> 0 THEN (v % 40)::TINYINT END few,
        CASE WHEN n % 5000 = 1 THEN 9223372036854775807 WHEN n % 5000 = 2 THEN -9223372036854775808 WHEN n % 7 = 3 THEN NULL ELSE v * 1000003 END big, (v / 100)::DECIMAL(12, 2) m, (v / 100)::DECIMAL(28, 2) w,
        CASE WHEN n % 9000 = 1 THEN 'nan'::DOUBLE WHEN n % 9000 = 2 THEN 'inf'::DOUBLE WHEN n % 9000 = 3 THEN '-inf'::DOUBLE WHEN n % 50 = 4 THEN -0.0 WHEN n % 50 = 5 THEN 0.0 WHEN n % 13 = 6 THEN NULL ELSE (v - 300000) / 7.0 END x,
        TIMESTAMP '2026-01-01' + INTERVAL 1 SECOND * v ts, DATE '2000-01-01' + (v % 9000)::INTEGER d, 't' || v % 500 t, n % 2 = 0 b FROM (SELECT n, n * 31 % {groups} g, {at} v FROM range({n}) r(n)) ORDER BY n) TO '{T}/t{k}.parquet'""")
COLS = ['v', 'v', 'i', 'few', 'big', 'big', 'm', 'w', 'x', 'x', 'ts', 'd', 't']
def value():
    c = C(COLS)
    return C([c, c, c, c, 'v + 1', '-x', 'i % 100']) if c != 't' else c
def one():
    keep = C(['', '', '', '', f' FILTER ({C(["b", "v > 1000", "few = 3", "v < 0"])})'])
    if R.random() < .25: return f'list_sort(list(DISTINCT {C(["i % 3000", "few", "few", "t", "month(d)", "m", "i % 100", "b"])}){keep})'
    return f'{C(["min", "max"])}({value()}, {C([1, 2, 3, 5, 5, 10, 16, 17])}){keep}'
def query():
    t = f"'{T}/t{C([0, 0, 1, 1, 2, 2, 3, 4, 5])}.parquet'"
    keys = C(['g', 'g', 'g', 's', 's', 'g, s', 'b', 'few', ''])
    if R.random() < .1: return f'SELECT {C(["g", "g % 1000 k, s", "7 k", "few, s"])}, list_sort(list(DISTINCT {C(["few", "t", "month(d)", "b", "i % 3000"])})) c0 FROM {t} GROUP BY ALL'
    calls = [one() for _ in range(C([1, 1, 2, 2, 3]))]
    if R.random() < .3:
        x = value(); calls = [f'{f}({x}, {C([1, 2, 5])})' for f in ('min', 'max')] + calls[1:]
    calls += [C(['count(*)', 'sum(i)', 'max(v)', 'min(t)', 'count(DISTINCT few)', 'median(v)', 'quantile_disc(v, 0.9)']) for _ in range(C([0, 0, 1, 2]))]
    where = C(['', '', '', ' WHERE b', ' WHERE v > 5000', ' WHERE few IS NOT NULL', ' WHERE v < 0'])
    names = ', '.join(f'{c} c{i}' for i, c in enumerate(calls))
    if not keys: return f'SELECT {names} FROM {t}{where}'
    if ',' in keys or R.random() < .85: return f'SELECT {keys}, {names} FROM {t}{where} GROUP BY {C([keys, keys, keys, f"ROLLUP ({keys})"]) }{C(["", "", "", " HAVING count(*) > 20", " HAVING max(v) > 9000"])}'
    return f'SELECT q.{keys}, k.n, c0 FROM (SELECT {keys}, {names} FROM {t}{where} GROUP BY {keys}) q JOIN (SELECT DISTINCT {keys} n FROM {t} WHERE v % 100 < 7) k ON k.n = q.{keys}'
def plain(v):
    if v is None: return 'NULL'
    if isinstance(v, (list, tuple)): return '[' + ', '.join(map(plain, v)) + ']'
    return str(v)
def same(x, y):
    if x == y: return True
    a, b = x.strip('[]').split(', '), y.strip('[]').split(', ')
    if len(a) != len(b): return False
    for p, q in zip(a, b):
        if p == q: continue
        try:
            if abs(float(p) - float(q)) > 1e-9 * max(abs(float(p)), abs(float(q)), 1): return False
        except ValueError: return False
    return True
# The sign of a zero or NaN and the last digits of a double don't decide which of two rows with a NULL key comes first.
place = lambda row: [re.sub(r'\d+\.\d{7,}', lambda m: f'{float(m[0]):.6f}', v.replace('-0.0', '0.0').replace('-nan', 'nan')) for v in row]
bad = refused = 0
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
    try: want = sorted(([plain(v) for v in r] for r in db.execute(q).fetchall()), key=place)
    except duckdb.Error: refused += 1; continue
    p = subprocess.run([BIN, *C([[], [], ['--workers', '1'], ['--memory', '60']]), q], capture_output=True, text=True, timeout=300)
    got = sorted((g or [""] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us='))), key=place)
    if p.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q, p.stderr[:300], [(g, w) for g, w in zip(got, want) if not all(map(same, g, w))][:1], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
sys.exit(bad > 0)
