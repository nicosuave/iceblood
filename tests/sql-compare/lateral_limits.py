# lateral_limits.py BIN SEED N: LATERAL and scalar subqueries with ORDER BY .. LIMIT for each outer row, tied to it by one or two keys of different
# types, by ranges and expressions, with nulls, OFFSET, joins inside and selective outer rows,
# against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-lateral-'); db = duckdb.connect()
for k, n in enumerate([0, 4, 300, 30000]):
    db.execute(f"""COPY (SELECT n, CASE WHEN n % 9 <> 0 THEN (n * 37 % 211 - 20)::INTEGER END i, CASE WHEN n % 8 <> 0 THEN n * 31 % 190 END::BIGINT b, (n * 7 % 100)::UTINYINT u, CASE WHEN n % 6 <> 0 THEN 'k' || n * 13 % 50 END s,
        CASE WHEN n % 7 <> 0 THEN DATE '2026-01-01' + (n % 60)::INTEGER END d, (n * 3 % 40 - 10) / 2.0 x, (n * 11 % 300)::DECIMAL(9, 2) m, CASE WHEN n % 5 <> 0 THEN n * 17 % 1000 END v FROM range({n}) r(n)) TO '{T}/t{k}.parquet'""")
def table(few=False): return f"'{T}/t{C([0, 1, 1, 2, 2] if few else [0, 1, 2, 3, 3, 3])}.parquet'"
KEYS = ['i', 'i', 'b', 'b', 'u', 's', 'd', 'x', 'm']
def tie():
    a = C(KEYS)
    b = C(['i', 'b', 'u', 'm']) if a in 'ibum' and R.random() < .3 else a
    return C([f'q.{a} = p.{b}'] * 6 + [f'p.{b} = q.{a}', f'q.{a} = p.{b} + 1' if a in 'ibum' else f'q.{a} = p.{b}', f'q.{a} IS NOT DISTINCT FROM p.{b}', f'q.{a} + 1 = p.{b}' if a in 'ibum' else f'p.{b} = q.{a}', f'q.{a} <= p.{b} AND q.n < 40'])
def inside(value):
    on = [tie() for _ in range(C([1, 1, 1, 2]))] + ([C(['q.v > 100', 'q.v > p.n', 'q.n % 2 = 0', '1000 / q.v > 5', 'q.s IS NOT NULL'])] if R.random() < .4 else [])
    source = f'{table()} q'
    if R.random() < .15: source += f" JOIN {table(True)} z ON z.n = q.u"
    order = C(['q.v', 'q.v DESC', 'q.v DESC NULLS LAST', 'q.v NULLS FIRST', 'q.d DESC', 'q.s', 'q.m DESC', '-q.v']) + ', q.n'
    limit = f'LIMIT {C([1, 1, 1, 2, 3])}' if value is None or R.random() < .7 else 'LIMIT 1'
    if value: limit = 'LIMIT 1'
    if R.random() < .15: limit += f' OFFSET {C([1, 2])}'
    what = value or C(['q.n a, q.v b', 'q.n a, q.v + p.n b', 'q.n a, 100 / q.v b', 'q.n a, q.s b', 'q.n a, coalesce(q.v, 7) b', '*'.replace('*', 'q.n a, q.m b')])
    return f'SELECT {what} FROM {source} WHERE {" AND ".join(on)} ORDER BY {order} {limit}'
def query():
    where = C(['', '', '', 'WHERE p.n < 3', 'WHERE p.u = 7', "WHERE p.s = 'k3'", 'WHERE p.i IS NOT NULL'])
    few = f'(SELECT * FROM {table(True)} {where.replace("p.", "")}) p'
    if R.random() < .3: return f"SELECT p.n, ({inside(C(['q.v', 'q.n', 'q.s', 'q.m', 'q.v + p.n']))}) w FROM {few}"
    join = C([', LATERAL ({}) l', ' JOIN LATERAL ({}) l ON true', ' LEFT JOIN LATERAL ({}) l ON true', ' LEFT JOIN LATERAL ({}) l ON l.a > p.n', ' CROSS JOIN LATERAL ({}) l'])
    if R.random() < .2: return f'SELECT count(*), sum(l.a) FROM {few}{join.format(inside(None))}'
    return f'SELECT p.n, l.* FROM {few}{join.format(inside(None))}'
def same(x, y):
    if x == y: return True
    try: return abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y)), 1)
    except ValueError: return False
bad = refused = failed = 0
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) y'
    try: want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; want = None
    p = subprocess.run([BIN, *C([[], [], ['--workers', '1'], ['--memory', '6']]), q], capture_output=True, text=True, timeout=120)
    if want is None: failed += p.returncode != 0; continue
    got = sorted(g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    if p.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q, p.stderr[:300], [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:3], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB, {failed} of them by both')
sys.exit(bad > 0)
