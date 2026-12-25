"""small_steps.py BIN SEED N [OPTIONS...]: chains of three to nine CTEs over tables of 0 to 40 rows, each materialized and with expressions of other types than the one before: numbers past 64 bits, decimals, texts, lists, dates, booleans,
TRY and TRY_CAST of what fails, NULL constants, CASE; with filters, groupings, windows, DISTINCT, joins, unions and correlated subqueries between them, against DuckDB. Pipelines hand their registers on, and must not see what the last one left there."""
import csv, io, os, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N, OPTS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
R = random.Random(SEED); C = R.choice; db = duckdb.connect()
# Expressions of each type over columns of every type: i BIGINT, h HUGEINT, d DECIMAL(18, 3), f DOUBLE, s VARCHAR, l BIGINT[], t DATE, b BOOLEAN.
E = {
    'i': ['i + 1', 'i * 3 - 7', 'i % 5', 'NULL::bigint', '7::bigint', 'length(s)::bigint', 'len(l)::bigint', 'l[1]', 'l[2]', 'TRY_CAST(s AS bigint)', 'TRY((i * 9000000000000000)::int)::bigint', 'CASE WHEN b THEN i END', 'CASE WHEN i % 2 = 0 THEN i ELSE NULL END', "datediff('day', date '2024-01-01', t)", '(h % 1000)::bigint', 'coalesce(i, 3)', 'nullif(i, 2)', 'TRY_CAST(h AS bigint)', 'ascii(s)::bigint', '-i'],
    'h': ['h + 1', 'i::hugeint * 1000000000000000000000', 'NULL::hugeint', '170141183460469231731687303715884105::hugeint', 'h * 2 % 1000000000000000000007', 'CASE WHEN b THEN h ELSE i END', 'i::hugeint', 'coalesce(h, i)', '-h', 'TRY(h * 100000000000000000000)', 'greatest(h, i)'],
    'd': ['d + 1.5', '(i / 8)::decimal(18, 3)', 'NULL::decimal(18, 3)', '2.125::decimal(18, 3)', 'round(d, 1)::decimal(18, 3)', 'CASE WHEN i > 3 THEN d END', 'TRY_CAST(s AS decimal(18, 3))', 'abs(d)', 'least(d, 4)::decimal(18, 3)'],
    'f': ['f * 0.5', 'i::double / 4', 'NULL::double', "'nan'::double", '0.25::double', 'd::double', 'CASE WHEN b THEN f ELSE 1 END', 'TRY_CAST(s AS double)', 'TRY(sqrt(f))', "nullif(f, 0.25)", 'floor(f)'],
    's': ["s || 'x'", "'v' || i", 'NULL::varchar', "'constant text of some length'", 'i::varchar', 'upper(s)', "left(s, 3)", "CASE WHEN b THEN s ELSE 'no' END", 'd::varchar', "coalesce(s, '12')", 't::varchar', "''", 'l::varchar', "replace(s, 'x', 'yy')", "nullif(s, 'v2')", 'h::varchar'],
    'l': ['[i, NULL, 3]', '[i]', 'NULL::bigint[]', '[]::bigint[]', 'list_sort(l)', 'l || [i]', 'CASE WHEN b THEN l END', 'list_transform(l, lambda x: x + i)', 'list_filter(l, lambda x: x > 1)', '[1, 2]::bigint[]', 'range(i % 4)'],
    't': ["date '2024-01-01' + i::int % 90", 'NULL::date', "date '1999-12-31'", 't + 1', 'TRY_CAST(s AS date)', 'CASE WHEN i > 2 THEN t END', "last_day(t)", "coalesce(t, date '2020-02-02')"],
    'b': ['i > 2', 's IS NULL', 'NULL::boolean', 'true', 'b AND i > 1', 'NOT b', 'b OR s > \'v\'', 'i IN (1, 4, NULL)', 'h > i', 'f > 1', "s LIKE 'v%'", 'len(l) > 1', 't > date \'2024-01-05\'', 'd = 2.125', 'b IS NOT TRUE'],
}
AGG = {'i': ['sum(i)::bigint', 'count(*)', 'count(DISTINCT s)', 'max(i)', 'min(i)', 'count(b)', 'max(len(l))::bigint'], 'h': ['max(h)', 'min(h)', 'sum(i)::hugeint'], 'd': ['max(d)', 'min(d)', 'sum(d)::decimal(18, 3)'], 'f': ['max(f)', 'min(f)'], 's': ['max(s)', 'min(s)', "string_agg(i::varchar, ',' ORDER BY i, r)"],
       'l': ['list(i ORDER BY i, r)', 'max(l)'], 't': ['max(t)', 'min(t)'], 'b': ['bool_and(b)', 'bool_or(b)', 'max(b)']}
KEYS = list(E); WHERE = ['', '', '', ' WHERE i > 1', ' WHERE b', ' WHERE s IS NOT NULL', ' WHERE i % 2 = 0 OR s IS NULL', ' WHERE false', " WHERE s > 'v1'", ' WHERE h > 3', ' WHERE coalesce(b, true)', ' WHERE l IS NOT NULL']
def cols(p=0): return ', '.join(f'{C(E[k]) if R.random() < .7 else k} AS {k}' for k in KEYS)


def step(k):
    p, q = f'c{k - 1}', f'c{R.randrange(k)}'
    return C([
        lambda: f'SELECT r, {cols()} FROM {p}{C(WHERE)}', lambda: f'SELECT r, {cols()} FROM {p}{C(WHERE)}', lambda: f'SELECT r, {cols()} FROM {p}{C(WHERE)}', lambda: f'SELECT min(r) r, {", ".join(f"{C(AGG[x])} AS {x}" for x in KEYS)} FROM {p}{C(WHERE)}{C(["", " GROUP BY s", " GROUP BY b", " GROUP BY i % 3", " GROUP BY t"])}',
        lambda: f'SELECT r, {cols()} FROM {p} UNION ALL SELECT r + 100, {cols()} FROM {q}{C(WHERE)}', lambda: f'SELECT x.r, x.i, y.h, x.d, y.f, y.s, x.l, y.t, x.b FROM {p} x {C(["JOIN", "LEFT JOIN"])} {q} y ON x.{C("istb")} = y.{C("i")} AND x.r <= y.r'.replace('x.s = y.i', 'x.s = y.i::varchar').replace('x.t = y.i', 'x.r = y.i').replace('x.b = y.i', 'x.b = (y.i > 1)'),
        lambda: f'SELECT r, sum(i) OVER (ORDER BY r, i, h, d, f, s, l, t, b)::bigint i, h, max(d) OVER (PARTITION BY b) d, f, max(s) OVER (PARTITION BY i % 3) s, l, min(t) OVER () t, b FROM {p}', lambda: f'SELECT DISTINCT r, {cols()} FROM {p}{C(WHERE)}',
        lambda: f'SELECT r, (SELECT max(y.i) FROM {q} y WHERE y.r < x.r) i, h, (SELECT max(y.d) FROM {q} y) d, f, s, l, t, x.i IN (SELECT y.i FROM {q} y WHERE y.b) b FROM {p} x', lambda: f'SELECT * FROM (SELECT * FROM {p} ORDER BY r, i, h, d, f, s, l, t, b LIMIT {C([0, 1, 5])}) x', lambda: f'SELECT r, {cols()} FROM {p}, (VALUES (1), (NULL)) v(z) WHERE z IS NULL OR r < z'])()


def query():
    n = C([0, 1, 1, 3, 12, 40]); m = C(['', ' MATERIALIZED', ' MATERIALIZED', ' MATERIALIZED'])
    base = f"SELECT r, CASE WHEN r % 7 < 6 THEN r % 9 END i, r::hugeint * r h, (r / 4)::decimal(18, 3) d, r / 8.0::double f, CASE WHEN r % 4 > 0 THEN 'v' || r % 5 END s, CASE WHEN r % 5 > 0 THEN [r, r % 3] END l, date '2024-01-01' + (r % 20)::int t, CASE WHEN r % 3 > 0 THEN r % 2 = 0 END b FROM range({n}) x(r)"
    k = C([2, 4, 6, 8]); ctes = [f'c0 AS{m} ({base})'] + [f'c{j} AS{C(["", m, m])} ({step(j)})' for j in range(1, k + 1)]
    return f'WITH {", ".join(ctes)} SELECT {", ".join(f"{x}::varchar {x}" for x in ["r"] + KEYS)} FROM (SELECT * FROM c{k} UNION ALL SELECT * FROM c{R.randrange(k + 1)} UNION ALL SELECT * FROM c{k // 2}) LIMIT 5000'


def ours(q):
    try: p = subprocess.run([BIN, '--no-init', *OPTS, q], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired: return 'HUNG'
    return p.stderr[:300] if p.returncode else sorted(list(csv.reader(io.StringIO(p.stdout)))[1:])
def near(a, b):
    # The sign of a NaN isn't compared.
    a, b = a.replace('-nan', 'nan'), b.replace('-nan', 'nan')
    try: return a == b or abs(float(a) - float(b)) <= 1e-9 * abs(float(b))
    except ValueError: return False
asked = []; refused = both = bad = 0
for _ in range(N):
    q = query()
    try: asked.append((q, sorted([['NULL' if v is None else v for v in r] for r in db.execute(q).fetchall()])))
    except duckdb.Error as e: asked.append((q, str(e)))
with ThreadPoolExecutor(3) as pool:
    for (q, want), got in zip(asked, pool.map(lambda a: ours(a[0]), asked)):
        if isinstance(want, str): refused += 1; continue
        if len(want) >= 5000 or got == want or not isinstance(got, str) and len(got) == len(want) and all(near(a, b) for x, y in zip(got, want) for a, b in zip(x, y)): continue
        bad += 1
        if bad <= int(os.environ.get('SHOW', 8)): print('BAD', q, '\n   ', got if isinstance(got, str) else ([a for a in got if a not in want][:2], [a for a in want if a not in got][:2], len(got), len(want)), flush=True)
        elif 'WHY' in os.environ: print(got[:150] if isinstance(got, str) else 'DIFFERS')
print(f'{SEED}: {N} queries, {refused} refused by DuckDB, {bad} bad'); sys.exit(bad > 0)
