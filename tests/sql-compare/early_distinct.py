# early_distinct.py BIN SEED N: joins of tables with 600,000 to 1,200,000 rows, many of them repeated, under aggregates that ignore repeats, count(DISTINCT x),
# min and max, and under some that don't: self joins by user and day, outer, semi and anti joins, ranges beside the keys, filters, nulls and
# expressions as keys, against DuckDB. It prints how many take repeated rows once.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-distinct-'); db = duckdb.connect()
# Sessions of 8 rows, one after the other; the same user again far away; and one row for each.
for k, (n, each) in enumerate([(1_200_000, 8), (1_200_000, 5), (600_000, 20), (1_100_000, 1), (3000, 3)]):
    db.execute(f"""COPY (SELECT n, CASE WHEN n // {each} % 50 <> 0 THEN (n // {each} * 7919 % 60000)::INTEGER END u, TIMESTAMP '2026-01-01' + INTERVAL 1 SECOND * (n * 13 // {each} * {each}) ts, (n // {each} * 31 % 9)::TINYINT c,
        CASE WHEN n // {each} % 11 <> 0 THEN 'ch' || n // {each} * 7 % 6 END s, CASE WHEN n % 3 <> 0 THEN n % 40 END v, (n // {each} % 50)::DECIMAL(8, 2) m, (n // {each} % 20) / 4.0 x FROM range({n}) r(n)) TO '{T}/t{k}.parquet'""")
def table(): return f"'{T}/t{C([0, 0, 0, 1, 1, 2, 3, 4])}.parquet'"
def query():
    left = table(); right = left if R.random() < .6 else table()
    on = ['b.u = a.u', C(['b.ts::DATE = a.ts::DATE + 1', 'b.ts::DATE = a.ts::DATE', "date_trunc('week', b.ts) = date_trunc('week', a.ts)", 'b.ts::DATE BETWEEN a.ts::DATE + 1 AND a.ts::DATE + 7', 'b.ts::DATE > a.ts::DATE', 'b.c = a.c', 'b.s = a.s AND b.ts::DATE = a.ts::DATE', 'b.x = a.x', 'b.u + 1 > a.c'])]
    if R.random() < .3: on.append(C(["b.s = 'ch1'", 'a.c > 3', 'b.v IS NOT NULL', 'a.c < b.c', 'a.v < b.v AND a.c = b.c', 'b.m > a.x']))
    aggs = [C(['count(DISTINCT a.u)', 'count(DISTINCT a.u)', 'count(DISTINCT a.u) FILTER (WHERE a.c > 4)', 'count(DISTINCT a.s)', 'max(a.ts)', 'min(a.m)', 'max(a.s)', 'min(a.x)', 'sum(DISTINCT a.c)', 'max(a.v)', 'count(DISTINCT a.u % 100)', 'min(a.c + 1)'] + ([] if kind_is_semi else ['count(DISTINCT b.u)', 'count(DISTINCT b.s)', 'max(b.ts)', 'max(a.c * b.c)', 'min(b.ts - a.ts)', 'count(DISTINCT b.ts::DATE)'])) for _ in range(C([1, 1, 2, 3]))]
    if R.random() < .1: aggs.append(C(['count(*)', 'sum(a.v)', 'avg(a.c)']))
    keys = C([[], ['a.c'], ['a.s'], ['a.ts::DATE'], ["date_trunc('month', a.ts)"], ['a.x'], ['a.c', 'a.s'], ['a.m % 3']])
    where = C(['', '', '', ' a.c <> 2', " a.s LIKE 'ch%'", " a.ts < '2026-02-01'", ' a.v > 5', ' a.u % 10 = 3'])
    if kind_is_semi: source = f'{left} a WHERE {C(["EXISTS", "EXISTS", "NOT EXISTS"])} (SELECT 1 FROM {right} b WHERE {" AND ".join(on)})' + (' AND' + where if where else '')
    else: source = f'{left} a {C(["JOIN", "JOIN", "LEFT JOIN", "RIGHT JOIN"])} {right} b ON {" AND ".join(on)}' + (' WHERE' + where if where else '')
    text = f'SELECT {", ".join([f"{k} k{i}" for i, k in enumerate(keys)] + [f"{a} a{i}" for i, a in enumerate(aggs)])} FROM {source}'
    if keys: text += f' GROUP BY {", ".join(str(i + 1) for i in range(len(keys)))}'
    return text
def same(x, y):
    if x == y: return True
    try: return abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y)), 1)
    except ValueError: return False
bad = refused = fired = 0
for _ in range(N):
    kind_is_semi = R.random() < .25
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
    try: want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error: refused += 1; continue
    p = subprocess.run([BIN, '--stats', *C([[], [], ['--workers', '1'], ['--memory', '40']]), q], capture_output=True, text=True, timeout=300)
    fired += 'are taken once' in p.stdout + p.stderr
    got = sorted(g for g in csv.reader(io.StringIO(p.stdout[p.stdout.index('\n') + 1:] if '\n' in p.stdout else '')) if len(g) == len(want[0] if want else g))
    if p.returncode or len(got) != len(want) or not all(all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q, p.stderr[:200], [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:3], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB, {fired} take repeated rows once')
sys.exit(bad > 0)
