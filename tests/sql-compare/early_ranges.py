# early_ranges.py BIN SEED N: aggregates over joins by ranges that read one of the tables: running and rolling totals over days, months and hours by
# self joins, LEFT JOIN and correlated subqueries, with nulls, keys of both tables, equalities beside the ranges, filters, averages and HAVING,
# against DuckDB. It prints how many group a table before the join.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-ranges-'); db = duckdb.connect()
for k, n in enumerate([0, 5, 2000, 20000]):
    db.execute(f"""COPY (SELECT n, n % 7 g, CASE WHEN n % 5 <> 0 THEN n * 37 % 200 - 100 END a, CASE WHEN n % 6 <> 0 THEN n * 31 % 40 END b, (n * 13 % 1000)::DECIMAL(9, 2) m, (n * 7 % 90)::DECIMAL(30, 1) w, n % 1001 / 4.0 d, CASE WHEN n % 6 <> 0 THEN 'x' || n % 4 END s,
        CASE WHEN n % 97 <> 0 THEN TIMESTAMP '2026-01-01' + INTERVAL 1 MINUTE * (n * 7919 % 40000) END ts, DATE '2026-01-01' + (n % 60)::INTEGER AS dt FROM range({n}) r(n)) TO '{T}/t{k}.parquet'""")
def table(): return f"'{T}/t{C([0, 1, 2, 3, 3, 3])}.parquet'"
def query():
    big, small = table(), table()
    kind = C(['day', 'day', 'day', 'date', 'month', 'hour', 'number', 'number', 'raw'])
    end = {'day': 'ts::DATE', 'date': 'dt', 'month': "date_trunc('month', ts)", 'hour': "date_trunc('hour', ts)", 'number': 'b', 'raw': 'ts'}[kind]
    if kind == 'raw': days = "(SELECT DISTINCT ts::DATE x, g % 3 g FROM " + small + ")"
    elif kind == 'hour': days = f"(SELECT DISTINCT {end} x, g % 3 g FROM {small} WHERE n % 50 = 0)"
    else: days = C([f'(SELECT DISTINCT {end} x, g % 3 g FROM {small})', f'(SELECT {end} x, min(g) g FROM {small} GROUP BY 1)'] + ([f"(SELECT DATE '2025-12-30' + r::INTEGER x, r % 3 g FROM range({R.randrange(1, 90)}) t(r))"] * 2 if kind in ('day', 'date') else []))
    e = end.replace('ts', 'q.ts').replace('dt', 'q.dt') if kind != 'number' else 'q.b'
    step = {'day': str(R.randrange(0, 31)), 'date': str(R.randrange(0, 31)), 'month': 'INTERVAL 1 MONTH', 'hour': f'INTERVAL {R.randrange(1, 48)} HOUR', 'number': str(R.randrange(0, 12)), 'raw': 'INTERVAL 1 DAY'}[kind]
    on = C([f'{e} <= p.x', f'{e} <= p.x', f'{e} < p.x', f'{e} >= p.x', f'{e} BETWEEN p.x - {step} AND p.x', f'{e} BETWEEN p.x - {step} AND p.x', f'{e} > p.x - {step} AND {e} <= p.x', f'{e} >= p.x AND {e} < p.x + {step}', f'{e} <> p.x AND {e} >= p.x', f'({e} <= p.x OR q.b > 30)', f'{e} IS NOT DISTINCT FROM p.x AND q.b >= p.g'])
    if R.random() < .25: on += C([' AND q.g = p.g', ' AND q.g > p.g', ' AND q.a > 0', ' AND p.g = 1', ' AND q.g + p.g < 5'])
    values = ['q.a', 'q.a', 'q.m', 'q.d', 'q.n', 'q.a + 1', 'q.w', 'q.a * q.b', 'coalesce(q.a, 7)', '-q.a']
    def one():
        v = C(values); f = C([''] * 6 + [' FILTER (WHERE q.g > 3)', ' FILTER (WHERE q.a > p.g)'])
        return C([f'count(*){f}', f'count(*){f}', f'sum({v}){f}', f'sum({v}){f}', f'sum({v}){f}', f'min({v}){f}', f'max({v}){f}', f'count({v}){f}', f'avg({v}){f}', f'max(q.s){f}', f'count(DISTINCT q.g){f}', f'count(DISTINCT {v}){f}', f'count(DISTINCT q.s){f}', f'sum(DISTINCT q.a){f}', 'sum(p.g)', f'max(q.ts){f}', 'sum(100 / q.a)', f'sum(q.a + p.g)'])
    if R.random() < .25:
        inner = f'(SELECT {C(["count(*)", "sum(q.a)", "max(q.m)", "avg(q.d)", "count(q.a)", "min(q.s)"])} FROM {big} q WHERE {on})'
        return f'SELECT p.x, p.g, {inner} v FROM {days} p' + C(['', ' WHERE p.g < 2'])
    keys = C([['p.x'], ['p.x'], ['p.x'], ['p.x', 'p.g'], ['p.g'], ['p.x', 'q.g'], ['q.s'], ['p.x', 'q.s'], ["date_trunc('month', p.x)"] if kind not in ('number',) else ['p.x % 5'], ['p.x', 'q.b % 2']])
    aggs = [one() for _ in range(C([1, 1, 2, 3]))]
    where = C(['', '', '', '', 'WHERE q.b > 3', 'WHERE p.g < 2', 'WHERE q.s IS NOT NULL'])
    join = C(['JOIN', 'JOIN', 'JOIN', 'LEFT JOIN', 'LEFT JOIN', 'RIGHT JOIN'])
    first, second = (f'{days} p', f'{big} q') if R.random() < .7 else (f'{big} q', f'{days} p')
    text = f'SELECT {", ".join([f"{k} k{i}" for i, k in enumerate(keys)] + [f"{a} a{i}" for i, a in enumerate(aggs)])} FROM {first} {join} {second} ON {on} {where} GROUP BY {", ".join(str(i + 1) for i in range(len(keys)))}'
    if R.random() < .1: text += ' HAVING count(*) > 100'
    if R.random() < .15: text += f' ORDER BY {", ".join(str(i + 1) for i in range(len(keys)))} LIMIT 5'
    return text
def same(x, y):
    if x == y or x.strip('-') == y.strip('-') == 'nan': return True
    try: return abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y)), 1)
    except ValueError: return False
bad = refused = fired = 0
for _ in range(N):
    q = query()
    try: want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z').fetchall())
    except duckdb.Error: refused += 1; continue
    p = subprocess.run([BIN, '--stats', *C([[], ['--workers', '1'], ['--memory', '4']]), f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z'], capture_output=True, text=True, timeout=120)
    fired += 'by what its join by ranges reads' in p.stderr + p.stdout
    plain = subprocess.run([BIN, f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z'], capture_output=True, text=True, timeout=120)
    got = sorted(g or [''] for g in list(csv.reader(io.StringIO(plain.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    if p.returncode or plain.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q, plain.stderr[:300], [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:3], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB, {fired} grouped before the join')
sys.exit(bad > 0)
