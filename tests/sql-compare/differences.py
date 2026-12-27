# differences.py BIN SEED N: joins of every kind on comparisons of differences between the two sides, a.x - b.y < c, abs(..), date_diff(..),
# intervals, floating point numbers with NaN and infinity, numbers at the ends of their types, with and without equal keys. Against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-differences-'); db = duckdb.connect(); db.execute('SET threads = 1')
for k, n in enumerate([0, 40, 700, 700]):
    db.execute(f"""COPY (SELECT n i, CASE WHEN n % 11 <> 3 THEN (hash(n, {k}) % 900)::INTEGER - 300 END x, CASE WHEN n % 97 = 5 THEN 9223372036854775807 WHEN n % 97 = 6 THEN -9223372036854775807 ELSE (hash(n, 1, {k}) % 5000)::BIGINT - 2000 END y,
        (hash(n, 2, {k}) % 5)::INTEGER g, ((hash(n, 3, {k}) % 90000)::INTEGER / 100)::DECIMAL(9, 2) m, CASE n % 41 WHEN 1 THEN 'NaN' WHEN 2 THEN 'inf' WHEN 3 THEN '-inf' WHEN 4 THEN NULL ELSE ((hash(n, 4, {k}) % 1000) / 7)::VARCHAR END::DOUBLE d,
        CASE WHEN n % 53 = 4 THEN NULL ELSE DATE '1969-12-01' + (hash(n, 5, {k}) % 90)::INTEGER END dt, CASE WHEN n % 53 = 7 THEN NULL ELSE TIMESTAMP '1969-12-28 00:00:00' + to_microseconds((hash(n, 6, {k}) % 900000000000)::BIGINT) END ts,
        CASE n % 59 WHEN 1 THEN 'infinity'::TIMESTAMP WHEN 2 THEN '-infinity'::TIMESTAMP ELSE date_trunc('minute', TIMESTAMP '1969-12-28 00:00:00' + to_seconds((hash(n, 7, {k}) % 900000)::BIGINT)) END tf
        FROM range({n}) r(n)) TO '{T}/t{k}.parquet'""")
OP = ['<', '<=', '>', '>=', '=', '<', '<=']
def number(): return C([0, 1, 5, 50, -7, 300])
def difference():
    a, b = C([('a', 'b'), ('b', 'a')]); p = R.random()
    if p < .2: return C([f'{a}.x - {b}.x', f'{a}.x + {b}.x', f'{a}.x - {b}.x + 3', f'{a}.x - ({b}.x - 2)', f'{a}.x - {b}.g - {a}.g', f'5 - {a}.x + {b}.x', f'{a}.x + {a}.g - {b}.x']), str(number())
    if p < .4: return C([f'{a}.y::HUGEINT - {b}.y', f'{a}.i - {b}.i', f'{a}.i - {b}.x', f'{a}.i - {b}.i + 2', f'epoch_ms({a}.ts) - epoch_ms({b}.ts)', f'{a}.y // 2 - {b}.y // 2', f'{a}.i + {b}.i']), str(number())
    if p < .5: return C([f'{a}.m - {b}.m', f'{a}.m + {b}.m', f'{a}.m - {b}.m - 1.5']), C(['0', '1.25', '300', '-20.5'])
    if p < .6: return C([f'{a}.dt - {b}.dt', f'{a}.ts::DATE - {b}.dt']), str(C([0, 1, 7, -3]))
    if p < .75: return f"date_diff('{C(['day', 'hour', 'minute', 'second', 'day', 'hour', 'month'])}', {a}.{C(['ts', 'ts', 'tf'])}, {b}.{C(['ts', 'ts', 'tf'])})", str(number())
    if p < .85: return f'{a}.ts - {b}.ts', C(["INTERVAL '1 hour'", "INTERVAL '0 seconds'", "INTERVAL '2 days'", "INTERVAL '-90 minutes'"])
    return C([f'{a}.d - {b}.d', f'epoch({a}.ts) - epoch({b}.ts)', f'{a}.d - {b}.d', f'{a}.d - {b}.x']), C(['0.0::DOUBLE', '3.5::DOUBLE', '600', '-12.25::DOUBLE', '1e-9'])
def condition():
    d, c = difference(); p = R.random()
    if p < .4 and 'INTERVAL' not in c: return f'abs({d}) {C(["<", "<=", "<", "<=", "=", ">"])} {c.replace("-", "") if "e-" not in c else c}'
    if p < .5 and 'INTERVAL' not in c: return f'{d} BETWEEN {c} AND {c} + 20'
    if p < .6: return f'{c} {C(OP)} {d}'
    if p < .65 and 'INTERVAL' not in c and '.d' not in d: return f'{d} < {C(["a", "b"])}.g'
    return f'{d} {C(OP)} {c}'
def query():
    s, t = f"'{T}/t{C([1, 2, 2, 0])}.parquet'", f"'{T}/t{C([1, 3, 3, 3, 0])}.parquet'"
    on = ' AND '.join([condition()] + C([[], [], ['a.g = b.g'], ['a.g = b.g', 'a.x <> b.x'], ['a.x < b.x'], [condition()], [C(['a.x IS NULL OR b.g > 2', '(a.g + b.g) % 3 = 1', 'a.dt IS DISTINCT FROM b.dt', 'NOT (a.x > b.x)'])]])); p = R.random()
    if p < .5: return f'SELECT {C(["count(*), sum(a.i), sum(b.i)", "a.g, count(*), min(b.i)", "b.g, count(*), max(a.m)"])} FROM {s} a {C(["JOIN", "JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"])} {t} b ON {on} GROUP BY ALL'
    if p < .6: return f'SELECT count(*), sum(a.i + b.i + c.i) FROM {s} a, {t} b, \'{T}/t1.parquet\' c WHERE {on} AND c.g = b.g AND c.i < 9'
    if p < .8: return f'SELECT a.i FROM {s} a WHERE {C(["", "NOT "])}EXISTS (FROM {t} b WHERE {on})'
    return f'SELECT a.i, (SELECT {C(["count(*)", "max(b.i)"])} FROM {t} b WHERE {on}) n FROM {s} a'
bad = refused = 0
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
    try: want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; print('refused', str(e)[:200], q.replace(T, 'T')) if '-v' in sys.argv else None; continue
    p = subprocess.run([BIN, '--workers', C('14'), q], capture_output=True, text=True, timeout=300)
    got = sorted(g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    if p.returncode or got != want:
        bad += 1; print('BAD', q.replace(T, 'T'), p.stderr[:300], [x for x in zip(got, want) if x[0] != x[1]][:2], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
sys.exit(bad > 0)
