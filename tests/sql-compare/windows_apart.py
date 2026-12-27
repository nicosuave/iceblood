# windows_apart.py BIN SEED N: statistics, quantiles, distinct aggregates, arg_max, arg_min, first, last and any_value OVER (PARTITION BY ..) of whole partitions, beside other windows,
# in arithmetic, below filters, QUALIFY, ORDER BY with LIMIT, groupings and joins, and the same by correlated subqueries, with nulls in keys and
# values, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-apart-'); db = duckdb.connect(); db.execute('SET threads = 1')
# One value has three tenths of each column's rows, so that the most frequent one is never tied.
for k, n in enumerate([0, 2000, 20_000]):
    db.execute(f"""COPY (SELECT n i, CASE WHEN n % 7 <> 5 THEN n % 7 END g, 'g' || n % 9 h, CASE WHEN n % 11 <> 3 AND n % 7 <> 2 THEN CASE WHEN hash(n, 6) % 10 < 3 THEN 25 ELSE sqrt(hash(n) % 900)::INTEGER END END a, CASE WHEN n % 13 <> 3 THEN 'v' || CASE WHEN hash(n, 7) % 10 < 3 THEN 30 ELSE sqrt(hash(n, 1) % 2500)::INTEGER END END b,
        (hash(n, 2) % 100 < 70) c, (n // 3) few, (CASE WHEN hash(n, 9) % 10 < 3 THEN 50 ELSE sqrt(hash(n, 4) % 10000)::INTEGER END / 4)::DECIMAL(8, 2) m, (hash(n, 5) % 1000 / 8)::DOUBLE x FROM range({n}) r(n)) TO '{T}/t{k}.parquet'""")
def over(): return C(['PARTITION BY g', 'PARTITION BY g', 'PARTITION BY h', 'PARTITION BY g, c', 'PARTITION BY i % 5', ''])
# Without ties, and null for a few rows.
def by(): return C(['i', 'i * 7919 % 20011', 'nullif(i * 7919 % 20011, i % 40)', "DATE '2020-01-01' + (i * 31 % 20011)::INTEGER", '-(i / 4)::DOUBLE', '(i / 8)::DECIMAL(12, 3)'])
def picked(x, o):
    keep = C(['', '', '', ' FILTER (c)', ' FILTER (a > 20)', ' FILTER (i < 0)'])
    if R.random() < .15 and 'BY' in o: x = o.split('BY ')[1].split(',')[0]; return f'any_value({x}){keep} OVER ({o})'
    f = C([f'arg_max({x}, {by()})', f'arg_min({x}, {by()})', f'max_by({x}, {by()})', f'first({x} ORDER BY {by()} {C(["", "DESC"])} NULLS {C(["FIRST", "LAST"])}, i)', f'last({x} ORDER BY i)', f'any_value({x} ORDER BY i DESC)'])
    return f'{f}{keep} OVER ({o})'
def number(o):
    if R.random() < .3: return picked(C('amx'), o)
    keep = C(['', '', '', ' FILTER (c)', ' FILTER (a > 20)'])
    if 'few' in o or R.random() < .7: f = C(['median({})', 'quantile_cont({}, 0.9)', 'quantile_disc({}, 0.25)', 'mad({})']).format(C('amx')) + keep
    else: f = C(['mode(a)', 'mode(m)', 'entropy(b)', 'count(DISTINCT b)' + keep, 'sum(DISTINCT a)' + keep, 'avg(m)', 'count(*)' + keep, 'max(x)'])
    return f'{f} OVER ({o})'
def one():
    o = 'PARTITION BY few' if R.random() < .07 else over(); p = R.random()
    if p < .5: return number(o)
    if p < .65: return f'{C("amx")} - {number(o)}'
    if p < .75: return f'{number(o)} / 2 + {number(o)}'
    if p < .8: return picked(C(['b', 'h', 'b', 'c', '(i % 3 = 0)', 'a::VARCHAR']), over())
    if p < .87: return C(['mode(b) OVER ({})', 'histogram(a) OVER ({})', 'list_sort(list(DISTINCT b) OVER ({}))', 'quantile_disc(m, [0.1, 0.5]) OVER ({})', 'min(b) OVER ({})']).format(over())
    return C([f'row_number() OVER ({over()} ORDER BY i)', f'lag(a) OVER ({over()} ORDER BY i)', f'sum(a) OVER ({over()} ORDER BY i)', f'median(a) OVER ({over()} ORDER BY i ROWS 3 PRECEDING)'])
def correlated(t):
    f = C(['median({})', 'quantile_cont({}, 0.9)', 'mad({})', 'median({}) + max(x)', 'coalesce(median({}), -1)', 'count(*) + median({})']).format(C(['v.a', 'v.m', 'v.x'])).replace('(x)', '(v.x)')
    if R.random() < .4: f = C(['mode(v.a)', "string_agg(v.b, ',' ORDER BY v.i)", 'len(list(v.a))', 'list_sort(list(DISTINCT v.b))', 'mode(v.b) || max(v.b)', "string_agg(DISTINCT v.b, ',' ORDER BY v.b)", 'histogram(v.a)', 'entropy(v.b)'])
    on = C(['v.g = u.g', 'v.h = u.h', 'v.g = u.g AND v.c = u.c', 'v.g IS NOT DISTINCT FROM u.g', 'v.i % 5 = u.g', 'v.g + 1 = u.i % 9', 'v.g = u.g AND v.i % 5 = u.g', 'v.few = u.i'])
    if 'few' in on and 'mode' in f: on = 'v.g = u.g'
    inner = f'SELECT {f} FROM {t} v WHERE {on}' + C(['', '', ' AND v.c', ' AND v.a > 20', ' AND v.i < 0']) + C(['', '', '', ' HAVING count(*) > 100'])
    if R.random() < .3: return f'SELECT u.i, z FROM (SELECT * FROM {t} WHERE i % 50 = 0) u, LATERAL ({inner}) w(z)'
    if R.random() < .4 and ('median' in f or 'quantile' in f or 'mad' in f): return f'SELECT u.i FROM {t} u WHERE {C(["u.a", "u.m", "u.x"])} {C("<>")} ({inner})'
    return f'SELECT u.i, ({inner}) z FROM {t} u WHERE i % 50 = 0'
def query():
    t = f"'{T}/t{C([0, 1, 1, 2, 2])}.parquet'"; where = C(['', '', '', ' WHERE c', ' WHERE a > 20', ' WHERE i < 0'])
    if R.random() < .3: return correlated(t)
    names = ', '.join(f'{one()} c{i}' for i in range(C([1, 1, 2, 2, 3]))); p = R.random()
    if p < .3: return f'SELECT i, {names} FROM {t}{where}'
    if p < .5: return f'SELECT i, {names} FROM {t}{where} QUALIFY {C("amx")} {C("<>")} {number(over())}'
    if p < .6: return f'SELECT i, {names} FROM {t}{where} ORDER BY {number(over())} DESC NULLS LAST, i LIMIT {C([1, 10, 100])}'
    if p < .75: return f'SELECT k, count(*), round(sum(z), 6), max(w) FROM (SELECT {C("gh")} k, a, {number(over())} z, {number(over())} w FROM {t}{where}) y {C(["", "WHERE a > z ", "WHERE z IS NULL "])}GROUP BY k'
    if p < .85: return f'SELECT * FROM (SELECT i, {names} FROM {t}{where}) y {C(["", "LEFT ", "FULL "])}JOIN (SELECT i k, {number(over())} z FROM {t} WHERE i % 3 = 0) u ON y.i = u.k'
    return f'SELECT DISTINCT {number("PARTITION BY g")} z, g FROM {t}{where}'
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
