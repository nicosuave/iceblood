# gaps.py BIN SEED N: random queries on the time between moments against DuckDB: gaps between events by LAG, spans of groups, their
# MIN, MAX, order, groups, parts and comparisons with intervals, through subqueries, CTEs, CASE, COALESCE and unions.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-gaps-'); db = duckdb.connect()
tables = []
for k in range(5):
    n, step = C([0, 1, 3000, 40000, 40000]), C([1, 977, 86_400_000_000, 3_600_000_123, 10 ** 13])
    at = f"make_timestamp(({C(['i', '(i * 7919) % 10007', 'i - 5000'])} * {step})::BIGINT)"
    if C([0, 1]): at = f'CASE WHEN i % {C([2, 11])} = 0 THEN NULL ELSE {at} END'
    path = f'{T}/t{k}.parquet'
    db.execute(f"COPY (SELECT i, i * 31 % {C([1, 9, 2000])} g, {at} a, {at.replace('i ', '(i // 3) ')} b, (TIMESTAMP '2020-01-01' + to_days((i % 3000)::INT))::DATE d FROM range({n}) t(i)) TO '{path}' (ROW_GROUP_SIZE {C([2048, 122880])})")
    tables.append(f"'{path}'")
length = lambda: C(["INTERVAL 1 DAY", "INTERVAL 30 MINUTES", "INTERVAL '1 month'", "INTERVAL '-3 days'", "INTERVAL '0 seconds'", "INTERVAL '40 days 5 hours'", "INTERVAL 100000 HOURS"])
gap = lambda: C(['a - b', 'b - a', 'a - lag(a) OVER (PARTITION BY g ORDER BY a, i)', 'lead(b) OVER (ORDER BY i) - a', "a - TIMESTAMP '1970-01-05 03:04:05'", "d::TIMESTAMP - a",
                 'CASE WHEN i % 3 > 0 THEN a - b END', 'coalesce(a - b, b - a)', f'coalesce(a - b, {length()})', f'(a - b) + {length()}', 'CASE WHEN g = 1 THEN a - b ELSE INTERVAL 1 MONTH END'])
def query():
    t = C(tables); x = gap()
    inner = f'(SELECT i, g, a, b, {x} x FROM {t})'
    if R.random() < .2: inner = f'(SELECT i, g, x FROM {inner} UNION ALL SELECT i + 100000, g, {length()} FROM {t} WHERE i < 9)'
    if R.random() < .3: inner = f'(SELECT i, g, x FROM {inner} WHERE x {C(["<", ">=", "=", "<>"])} {length()})'
    where = C(['', '', f'WHERE x {C(["<", ">", "<=", "="])} {length()}', 'WHERE x IS NOT NULL', f'WHERE x BETWEEN {length()} AND {length()}'])
    # Equal intervals of several forms have no one that is the least, so their length is shown.
    alike = 'INTERVAL' not in inner.split(' x FROM')[0] and 'UNION' not in inner
    show = (lambda e: f'({e})::VARCHAR') if alike else (lambda e: f'epoch({e})')
    q = [f"SELECT {show('max(x)')}, {show('min(x)')}, count(x) FROM {inner} {where}", f"SELECT g, {show('max(x)')} m, {show('min(x)')} FROM {inner} {where} GROUP BY g ORDER BY g",
         f"SELECT count(x), count(*) FROM {inner} {where}", f"SELECT i, x::VARCHAR FROM {inner} {where} ORDER BY x{C(['', ' DESC'])} NULLS LAST, i LIMIT {C([5, 300])}",
         f"SELECT epoch(x), count(*) FROM {inner} {where} GROUP BY x ORDER BY 1 NULLS LAST", f"SELECT count(*), count(DISTINCT x) FROM {inner} {where}",
         f"SELECT {show('max(m)')}, {show('min(n)')} FROM (SELECT g, max(x) m, min(x) n FROM {inner} {where} GROUP BY g)",
         f"WITH c AS (SELECT * FROM {inner}) SELECT count(*), {show('max(p.x)')} FROM c p JOIN c q ON p.i = q.i AND p.x = q.x",
         f"SELECT i, {show('max(x) OVER (PARTITION BY g ORDER BY i ROWS 3 PRECEDING)')} FROM {inner} {where} ORDER BY i LIMIT 200",
         f"SELECT g, (max(a) - min(b))::VARCHAR d FROM {t} GROUP BY g ORDER BY max(a) - min(b) DESC NULLS LAST, g LIMIT 20",
         f"SELECT sum(extract({C(['day', 'hour', 'minute', 'microsecond'])} FROM x)), sum(epoch(x)::BIGINT) FROM {inner} {where}",
         f"SELECT count(*) FROM {t} WHERE a - b {C(['<', '>', '='])} {length()}", f"SELECT {show('max(x) FILTER (WHERE i % 2 = 0)')} FROM {inner} {where}", f"SELECT {show('max(DISTINCT x)')} FROM {inner} {where}"]
    return C(q)
def same(x, y):
    if x == y: return True
    try: return abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y)), 1)
    except ValueError: return False
bad = refused = 0
for _ in range(N):
    q = query()
    try: want = [['NULL' if v is None else str(v) for v in r] for r in db.execute(q).fetchall()]
    except duckdb.Error: refused += 1; continue
    p = subprocess.run([BIN, q], capture_output=True, text=True, timeout=120)
    got = [r or [''] for r in list(csv.reader(io.StringIO(p.stdout)))[1:]]
    if p.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q, p.stderr[:300], [x for x in zip(got, want) if x[0] != x[1]][:3], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
