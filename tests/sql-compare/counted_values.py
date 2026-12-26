# counted_values.py BIN SEED N: mode(), entropy() and histogram() of one to four columns in one query, by group and over all rows,
# beside counts, sums, averages and extremes, with nulls, groups without a value and no rows at all, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-counted-'); db = duckdb.connect(); db.execute('SET threads = 1')
# One value has three tenths of each column's rows, so that the most frequent one is never tied.
for k, n in enumerate([0, 3000, 20_000, 300_000]):
    db.execute(f"""COPY (SELECT n i, n % 7 g, 'g' || n % 40 h, CASE WHEN n % 11 <> 3 AND n % 7 <> 2 THEN CASE WHEN hash(n, 6) % 10 < 3 THEN 25 ELSE sqrt(hash(n) % 900)::INTEGER END END a, CASE WHEN n % 13 <> 3 THEN 'v' || CASE WHEN hash(n, 7) % 10 < 3 THEN 30 ELSE sqrt(hash(n, 1) % 2500)::INTEGER END END b,
        (hash(n, 2) % 100 < 70) c, DATE '2026-01-01' + CASE WHEN hash(n, 8) % 10 < 3 THEN 9 ELSE sqrt(hash(n, 3) % 400)::INTEGER END d, (CASE WHEN hash(n, 9) % 10 < 3 THEN 50 ELSE sqrt(hash(n, 4) % 10000)::INTEGER END / 4)::DECIMAL(8, 2) m, (hash(n, 5) % 1000 / 8)::DOUBLE x FROM range({n}) r(n)) TO '{T}/t{k}.parquet'""")
def one():
    c = C('aabbcdm'); f = C(['mode', 'mode', 'entropy', 'entropy', 'histogram'])
    return f'mode({c})' if f == 'mode' else f'round(entropy({c}), 9)' if f == 'entropy' else f'histogram({c})'
def query():
    t = f"'{T}/t{C([0, 1, 2, 2, 3])}.parquet'"; key = C(['', 'g', 'g', 'h', 'g, c', 'i % 3'])
    calls = [one() for _ in range(C([1, 2, 2, 2, 3, 4]))] + [C(['count(*)', 'sum(a)', 'avg(m)', 'min(b)', 'max(d)', 'count(b)', 'count(*) FILTER (c)', 'bool_or(c)', 'sum(m)']) for _ in range(C([0, 0, 1, 2]))]
    where = C(['', '', ' WHERE c', ' WHERE a > 20', ' WHERE i < 0'])
    names = ', '.join(f'{c} c{i}' for i, c in enumerate(calls))
    if not key: return f'SELECT {names} FROM {t}{where}'
    return f'SELECT {key}, {names} FROM {t}{where} GROUP BY {key}{C(["", "", "", " HAVING count(*) > 100", " HAVING entropy(b) > 1", " HAVING mode(a) > 20"])}'
bad = refused = 0
def same(x, y):
    if x == y: return True
    try: return abs(float(x) - float(y)) <= 1e-8 * max(abs(float(x)), 1)
    except ValueError: return False
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
    try: want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error: refused += 1; continue
    p = subprocess.run([BIN, *C([[], [], ['--memory', '30']]), '--workers', '1', q], capture_output=True, text=True, timeout=300)
    got = sorted(g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    if p.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q, p.stderr[:300], [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:2], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
sys.exit(bad > 0)
