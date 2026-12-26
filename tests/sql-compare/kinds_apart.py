# kinds_apart.py BIN SEED N: statistics from counts (mode, entropy, histogram), quantiles, lists of different values and distinct aggregates
# in one query, by group and over all rows, with nulls in keys and values, HAVING, QUALIFY, windows and joins over them, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-kinds-'); db = duckdb.connect(); db.execute('SET threads = 1')
# One value has three tenths of each column's rows, so that the most frequent one is never tied.
for k, n in enumerate([0, 3000, 20_000, 300_000]):
    db.execute(f"""COPY (SELECT n i, CASE WHEN n % 7 <> 5 THEN n % 7 END g, 'g' || n % 40 h, CASE WHEN n % 11 <> 3 AND n % 7 <> 2 THEN CASE WHEN hash(n, 6) % 10 < 3 THEN 25 ELSE sqrt(hash(n) % 900)::INTEGER END END a, CASE WHEN n % 13 <> 3 THEN 'v' || CASE WHEN hash(n, 7) % 10 < 3 THEN 30 ELSE sqrt(hash(n, 1) % 2500)::INTEGER END END b,
        (hash(n, 2) % 100 < 70) c, DATE '2026-01-01' + CASE WHEN hash(n, 8) % 10 < 3 THEN 9 ELSE sqrt(hash(n, 3) % 400)::INTEGER END d, (CASE WHEN hash(n, 9) % 10 < 3 THEN 50 ELSE sqrt(hash(n, 4) % 10000)::INTEGER END / 4)::DECIMAL(8, 2) m, (hash(n, 5) % 1000 / 8)::DOUBLE x FROM range({n}) r(n)) TO '{T}/t{k}.parquet'""")
def one():
    f = C('ccqqqdddp'); keep = C(['', '', '', '', f' FILTER ({C(["c", "a > 20", "i < 0"])})'])
    if f == 'c': c = C('aabcdm'); return C([f'mode({c})', f'mode({c})', f'round(entropy({c}), 9)', f'histogram({c})']) + C(['', '', '', keep])
    if f == 'q': c = C('amx'); return C([f'median({c})', f'quantile_cont({c}, 0.9)', f'quantile_disc({c}, [0.1, 0.5])', f'mad({c})', f'quantile_disc({c}, 0.25)']) + keep
    if f == 'd': c = C('abcdm'); return C([f'count(DISTINCT {c})', f"string_agg(DISTINCT {c}, ',' ORDER BY {c})", f"string_agg(DISTINCT {c}::VARCHAR, ',' ORDER BY {c}::VARCHAR DESC)", f'list_sort(list(DISTINCT {c}))', f'sum(DISTINCT a)', f'len(list(DISTINCT {c}))']) + C(['', '', '', keep])
    return C(['count(*)', 'sum(a)', 'round(avg(m), 9)', 'min(b)', 'max(d)', 'count(b)', 'bool_or(c)', 'sum(m)', 'round(stddev(x), 6)', 'list(i ORDER BY i)[1:3]', 'arg_max(b, i)']) + keep
def query():
    t = f"'{T}/t{C([0, 1, 2, 2, 3])}.parquet'"; key = C(['', '', 'g', 'g', 'h', 'g, c', 'i % 3', 'g + 1'])
    calls = [one() for _ in range(C([2, 2, 3, 3, 4, 6]))]
    if R.random() < .1: calls[0] = f'coalesce({calls[0]}::VARCHAR, {calls[1]}::VARCHAR)'
    where = C(['', '', '', ' WHERE c', ' WHERE a > 20', ' WHERE i < 0'])
    names = ', '.join(f'{c} c{i}' for i, c in enumerate(calls))
    if not key: return f'SELECT {names} FROM {t}{where}'
    q = f'SELECT {key.replace(", c", ", c AS cc")}, {names} FROM {t}{where} GROUP BY {key}'
    how = R.random()
    if how < .1: return q + C([' HAVING count(*) > 100', ' HAVING mode(a) > 20', ' HAVING median(m) > 11', ' HAVING count(DISTINCT b) > 30'])
    if how < .2: return f'SELECT *, sum(n) OVER () s FROM (SELECT {key.split(",")[0]} k, {names}, count(*) n FROM {t}{where} GROUP BY {key}) y'
    if how < .3: return f"SELECT {key.split(',')[0]} k, {names}, rank() OVER (ORDER BY count(DISTINCT a) DESC, median(m)) r FROM {t}{where} GROUP BY {key}"
    if how < .4: return f'SELECT * FROM (SELECT g k, {names} FROM {t}{where} GROUP BY g) y {C(["", "LEFT ", "FULL "])}JOIN (SELECT g k, {one()} z, {one()} w FROM {t} GROUP BY g) u ON y.k = u.k'
    if how < .45: return f'SELECT {names} FROM {t}{where} GROUP BY GROUPING SETS (({key}), ())'
    return q
bad = refused = 0
def same(x, y):
    if x == y: return True
    try: return abs(float(x) - float(y)) <= 1e-8 * max(abs(float(x)), 1)
    except ValueError: return False
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
    try: want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; print('refused', str(e)[:150]) if '-v' in sys.argv else None; continue
    p = subprocess.run([BIN, *C([[], [], ['--memory', '40']]), '--workers', C('14'), q], capture_output=True, text=True, timeout=300)
    got = sorted(g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    if p.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q.replace(T, 'T'), p.stderr[:300], [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:2], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
sys.exit(bad > 0)
