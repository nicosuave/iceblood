# rows_counted.py BIN SEED N: aggregates over all rows that nearly all have a FILTER or a CASE, against DuckDB: values, ranges and
# bounds that overlap or not, nulls, conditions that nothing meets, lists and quantiles, over filters, joins, unions and shared queries.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
csv.field_size_limit(1 << 30)
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-counted-'); db = duckdb.connect()
for k, n in enumerate([0, 3, 5000, 60000]):
    db.execute(f"""COPY (SELECT i, i % 7 g, CASE WHEN i % 11 <> 0 THEN i * 7919 % 1000 END v, (i * 31 % 977) / 7.0 d, CASE WHEN i % 5 <> 0 THEN 'e' || i % 13 END s,
        TIMESTAMP '2026-01-01' + INTERVAL 1 MINUTE * i AS ts, i % 3 = 0 b FROM range({n}) t(i)) TO '{T}/t{k}.parquet' (ROW_GROUP_SIZE {C([2048, 20000])})""")
def bound():
    x, v = C([('v', R.randrange(1000)), ('i', R.randrange(6000)), ('ts', f"TIMESTAMP '2026-01-{R.randrange(1, 30):02} 05:00:00'"), ('d', R.randrange(140))])
    return C([f'{x} < {v}', f'{x} >= {v}', f'{v} < {x}', f'{x} >= {v} AND {x} < {v} + {"INTERVAL 1 DAY" if x == "ts" else 50}'])
def condition(): return C([f"s = 'e{R.randrange(15)}'", f"s = 'e{R.randrange(15)}'", f'v = {R.randrange(1000)}', f's IN (\'e1\', \'e{R.randrange(15)}\')', bound(), bound(), bound(), 'b', 'NOT b', 'v IS NULL', 's IS NOT NULL', "s LIKE '%1'",
    'false', 'NULL', f"s = 'e3' OR g = {R.randrange(8)}", f'g = {R.randrange(8)} AND {bound()}', f"CASE WHEN g < 3 THEN b ELSE v > 500 END", 'v / g > 100', "coalesce(b, false)", f"ts::DATE = DATE '2026-01-0{R.randrange(1, 9)}'", 'i % 7 = 3'])
def aggregate(c):
    x = C(['i', 'v', 'd', 'g'])
    if R.random() < .35: return C([f'sum(CASE WHEN {c} THEN {x} END)', f'count(CASE WHEN {c} THEN 1 END)', f'max(CASE WHEN {c} THEN s ELSE NULL END)', f'avg(CASE WHEN {c} THEN i END)', f'sum(CASE WHEN {c} THEN i ELSE 0 END)', f'count(DISTINCT CASE WHEN {c} THEN v END)',
        f'median(CASE WHEN {c} THEN i END)', f'min(CASE WHEN {c} THEN ts END) FILTER (WHERE {condition()})'])
    return C([f'count(*)', f'count({x})', f'sum({x})', f'min(s)', f'max(ts)', f'count(DISTINCT v)', f'median(i)', f'quantile_cont(d, 0.9)', f'list(i ORDER BY i DESC)[:5]', f"string_agg(s, ',' ORDER BY i)", f'arg_max(s, i)', f'arg_min(i, i)', 'bool_or(b)', 'stddev(i)', 'list(v ORDER BY i)']) + f' FILTER (WHERE {c})'
def query():
    t = f"'{T}/t{C([0, 1, 2, 2, 3, 3, 3])}.parquet'"
    source = C([t, t, t, f'(SELECT * FROM {t} UNION ALL SELECT * REPLACE (i + 100000 AS i) FROM {t})', f'{t} JOIN (SELECT range g, range % 3 w FROM range(5)) USING (g)', f'{t} LEFT JOIN (SELECT range g, range % 3 w FROM range(5)) USING (g)', f'(SELECT * REPLACE (v + 1 AS v) FROM {t} WHERE g > 1)'])
    c, items = condition(), []
    for _ in range(C([1, 1, 2, 2, 3, 5])): items.append(aggregate(c if R.random() < .5 else condition()))
    if R.random() < .1: items.append(C(['count(*)', 'max(i)']))
    where = C(['', '', 'WHERE i % 3 = 1', 'WHERE v > 100', 'WHERE false'])
    if R.random() < .15: return f'WITH t AS (SELECT * FROM {source} {where}) SELECT * FROM (SELECT {items[0]} a0 FROM t), (SELECT {aggregate(condition())} b0 FROM t)'
    keys = C([''] * 9 + [' GROUP BY g'])
    return f'SELECT {", ".join(items)} FROM {source} {where}{keys}{C(["", "", "", " HAVING count(*) FILTER (WHERE b) > 1"])}'
def same(x, y):
    if x == y: return True
    try: return x.lower() == y.lower() or abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y)))
    except ValueError: return False
def order(r):
    # Two engines round a stddev differently, which must not change which rows are compared.
    out = []
    for v in r:
        try: out.append(f'{float(v):.6g}')
        except ValueError: out.append(v)
    return out
bad = refused = 0
for _ in range(N):
    q = query()
    try: want = sorted((['NULL' if v is None else v for v in r] for r in db.execute(f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z').fetchall()), key=order)
    except duckdb.Error: refused += 1; continue
    p = subprocess.run([BIN, q], capture_output=True, text=True, timeout=120)
    got = sorted((g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us='))), key=order)
    if p.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q, p.stderr[:300], [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:3], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
