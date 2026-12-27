# small_ranges.py BIN SEED N: count(DISTINCT) by group over values from small ranges, which bitmaps count: numbers, dates and texts whose range grows
# upward, downward or in both directions while rows come in, stays small, or gets too large after a while, with nulls, filters, several counts beside
# other aggregates, over joins, UNION ALL and subqueries, and with little memory, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; home = tempfile.mkdtemp(prefix='iceblood-ranges-'); db = duckdb.connect()
for k, n in enumerate([0, 1, 3000, 200_000, 900_000]):
    db.execute(f"""COPY (SELECT i, (hash(i) % 7)::INTEGER g, CASE WHEN hash(i, 1) % 20 > 0 THEN (hash(i, 2) % 3000)::BIGINT END h, 'k' || hash(i, 3) % 40 t, i // 1000 r,
        CASE WHEN hash(i, 4) % 10 > 0 THEN (hash(i, 5) % 300)::BIGINT - 150 END a, i // 3 up, -(i // 5)::BIGINT down, CASE WHEN i % 2 = 0 THEN i ELSE -i END apart,
        CASE WHEN i < {n} * 0.8 THEN (hash(i, 6) % 1000)::BIGINT ELSE (hash(i, 7) % 1000000007)::BIGINT END late, 9223372036854775807 - (hash(i, 8) % 70)::BIGINT most,
        -9223372036854775807 - 1 + (hash(i, 9) % 70)::BIGINT least, DATE '2024-02-20' + (hash(i, 10) % 900)::INTEGER d, (hash(i, 11) % 500 / 4)::DECIMAL(9, 2) m, (hash(i, 12) % 200)::DOUBLE / 8 x,
        CASE WHEN hash(i, 13) % 9 > 0 THEN 'page ' || hash(i, 14) % 400 END p, 'v' || i // 4 many, hash(i, 15) % 2 = 0 b, (hash(i, 16) % 90)::UTINYINT u FROM range({n}) t(i)) TO '{home}/t{k}.parquet' (ROW_GROUP_SIZE 30000)""")
VALUES = ['a', 'a', 'up', 'down', 'apart', 'late', 'most', 'least', 'd', 'm', 'x', 'p', 'p', 'p', 'many', 'b', 'u', 'i % 77', 'i & 1023', 'upper(p)', 'a * 1000', 't', 'g', 'date_trunc(\'month\', d)', 'length(p)']
def count(): return f"count(DISTINCT {C(VALUES)}){C(['', '', '', ' FILTER (b)', ' FILTER (a > 0)', ' FILTER (i < 100)'])}"
def other(): return C(['count(*)', 'sum(a)', 'max(p)', 'min(d)', 'count(p)', 'avg(m)', 'sum(DISTINCT a)', 'count(DISTINCT p)', 'max(up)'])
def table():
    t = f"'{home}/t{C([0, 1, 2, 3, 3, 4, 4, 4])}.parquet'"; p = R.random()
    if p < .1: return f"(SELECT * FROM {t} UNION ALL SELECT * FROM '{home}/t{C([2, 3])}.parquet') z"
    if p < .2: return f"(SELECT z.* FROM {t} z JOIN (SELECT DISTINCT h % 100 q FROM '{home}/t2.parquet') y ON z.a = y.q) z"
    return t + ' z'
def query():
    keys = C([['g'], ['h'], ['t'], ['r'], ['g', 't'], ['d'], ['b', 'g'], ['p'], ['h', 'g'], ['d', 'g'], ['i % 1000'], ['up'], ['t', 'p']])
    calls = [count()] + [C([count, other])() for _ in range(C([0, 0, 1, 2]))]; R.shuffle(calls)
    q = f"SELECT {', '.join(f'{k} k{i}' for i, k in enumerate(keys))}, {', '.join(f'{c} c{i}' for i, c in enumerate(calls))} FROM {table()}{C(['', '', '', ' WHERE a > -100', ' WHERE i % 3 = 0', ' WHERE p IS NOT NULL'])} GROUP BY {', '.join(keys)}{C(['', '', '', ' HAVING count(*) > 5'])}"
    if R.random() < .15: q = q.replace('GROUP BY ' + ', '.join(keys), f"GROUP BY ROLLUP ({', '.join(keys)})")
    return q
def shown(v): return 'NULL' if v in ('', 'NULL') or v is None else v
def same(x, y):
    if x == y: return True
    try: return abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), 1)
    except ValueError: return False
bad = refused = 0
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) y'
    try: want = sorted([shown(v) for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; print('refused', str(e)[:200]) if '-v' in sys.argv else None; continue
    run = subprocess.run([BIN, '--no-init', *C([[], [], [], ['--memory', '60']]), '--workers', C('1444'), q], capture_output=True, text=True, timeout=300)
    got = sorted([shown(v) for v in r] for r in list(csv.reader(io.StringIO(run.stdout)))[1:] if r and not r[0].startswith('time_us='))
    if run.returncode or len(got) != len(want) or not all(all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q.replace(home, ''), run.stderr[:300], len(got), len(want), next(((g, w) for g, w in zip(got, want) if not all(map(same, g, w))), ''), flush=True)
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
sys.exit(bad > 0 or refused > N / 4)
