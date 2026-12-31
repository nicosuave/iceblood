# each_element.py BIN SEED N: columns turned into rows by hand and grouped by their values, against DuckDB: a CASE over a cross join with VALUES, UNPIVOT, and
# UNION ALL of VALUES, with nulls, columns of several types, missing and repeated slots, an ELSE, filters of the table, of the slot and of the text, semi and anti joins with literal rows, computed arguments.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
csv.field_size_limit(1 << 30)
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-each-'); db = duckdb.connect()
for k, (n, size) in enumerate([(0, 5000), (40, 5000), (30000, 5000), (60000, 60000)]):
    db.execute(f"""COPY (SELECT n, n % 7 g, CASE WHEN n % 5 <> 0 THEN n * 37 % 20 - 10 END a, CASE WHEN n // 3000 % 3 = 1 THEN (n * 7919 % 650)::INTEGER END b, CASE WHEN n % 11 = 0 THEN n % 50 = 0 END c, NULL::BIGINT z, n * 3 u,
        CASE WHEN n % 4 <> 0 THEN CASE n % 1000 WHEN 9 THEN 'nan'::DOUBLE WHEN 10 THEN -0.0 WHEN 11 THEN 'inf'::DOUBLE ELSE (n * 13 % 40) / 4.0 END END f, CASE WHEN n % 9 > 3 THEN (n % 300)::DECIMAL(9, 2) / 4 END m,
        CASE WHEN n % 6 <> 0 THEN 'x' || n % 9 END s, CASE WHEN n % 13 <> 0 THEN (n % 17)::VARCHAR ELSE 'none' END t, CASE WHEN n % 2 = 0 THEN '' WHEN n % 3 = 0 THEN 'wide ' || n END w,
        CASE WHEN n % 8 <> 0 THEN DATE '2026-01-01' + (n % 90)::INTEGER END AS day, TIMESTAMP '2026-01-01' + INTERVAL (n) SECOND t1, TIMESTAMP '2026-01-01' + INTERVAL (n * 7 % 1000) SECOND t2, CASE WHEN n // 2000 % 2 = 1 THEN TIMESTAMP '2026-01-02' - INTERVAL (n) SECOND END t3 FROM range({n}) r(n)) TO '{T}/t{k}.parquet' (ROW_GROUP_SIZE {size})""")
COLUMNS = ['a', 'b', 'c', 'z', 'u', 'f', 'm', 's', 't', 'w', 'day', 't1']
# What all elements compute alike. The last fails for most rows, unless a filter leaves them out.
COMPUTED = ['min(coalesce(t3, t1 + coalesce(try_cast(t AS INTEGER), 0) * INTERVAL 1 HOUR))', 'max(coalesce(t3, t1 + coalesce(try_cast(t AS INTEGER), 0) * INTERVAL 1 HOUR))', 'sum(n * 3 + g)', 'max(n % 100 / 7.0)', 'min(nullif(g, 2) + n)', 'max(CASE WHEN g = 2 THEN n ELSE n + 9223372036854775800 END)']
LISTS = ["(VALUES ('0'), ('1'), ('none'), ('x1'), (''))", "(VALUES ('x1'), (NULL), ('3'))", "(VALUES ('x2'))", "(SELECT 'x' || i FROM range(4) r(i))"]
def listed():
    rows = C(LISTS)
    return C([f'v NOT IN (SELECT y FROM {rows} l(y))', f'v NOT IN (FROM {rows} l(y))', f'v IN (SELECT y FROM {rows} l(y))', f'NOT EXISTS (SELECT 1 FROM {rows} l(y) WHERE y = v)', f'EXISTS (FROM {rows} l(y) WHERE y = v)', 'k NOT IN (FROM (VALUES (1), (4)) l(y))'])
def aggregates():
    kinds = ['min(t1)', 'max(t2)', 'min(t1)', 'max(t2)', 'count(*)', 'count(v)', 'sum(n)', 'min(v)', 'max(length(v))', 'count(DISTINCT g)', 'sum(n) FILTER (WHERE g > 2)', "count(*) FILTER (WHERE v LIKE '%1')", 'arg_min(n, n)', 'min(k)', 'avg(k)', 'max(s)', 'median(n)'] + COMPUTED
    return [C(kinds) for _ in range(C([0, 1, 2, 2, 3]))]
def query():
    m = C([2, 3, 3, 5, 8, 12]); columns = [C(COLUMNS) for _ in range(m)]
    slots = list(range(m)); form = R.randrange(5); near = C(['', '', '', 'n % 3 = 1', 'g = 2', 'n < 20000', "t <> 'none'", 'a IS NOT NULL', 'n < 0', "s = 'x1'"])
    if R.random() < .5: near = ' AND '.join(x for x in [near, f'NOT coalesce({", ".join(c + "::VARCHAR" for c in columns)}) IS NULL'] if x)
    source = f"(SELECT * FROM '{T}/t{C([0, 1, 2, 2, 2, 3, 3])}.parquet' {'WHERE ' + near if near else ''})"
    if form < 4:
        there = list(slots)
        if R.random() < .15: there.append(C([C(slots), m, m + 1]))
        if R.random() < .1: there.append('NULL')
        if R.random() < .15: there.remove(C(slots))
        said = R.random() < .15
        arms = ' '.join(f'WHEN {i} THEN {c}::VARCHAR' for i, c in zip(slots, columns) if R.random() < .97)
        if R.random() < .15: arms += ' ELSE ' + C(["'other'", 's', 'NULL', 'upper(t)'])
        case = f'CASE k {arms} END' if ' WHEN' in ' ' + arms else 's'
        rows = f'(VALUES {", ".join(f"({i})" for i in there)}) x(k)' if form < 3 else f'unnest([{", ".join(map(str, there))}]) x(k)'
        source = f'(SELECT n, g, s, t, t1, t2, t3, k, {case} v FROM {source} t {C(["CROSS JOIN", ","]) if form < 3 else ","} {rows})'
    else:
        source = f'(SELECT n, g, s, t, t1, t2, t3, k, v FROM {source} t, LATERAL (VALUES {", ".join(f"({i}, {c}::VARCHAR)" for i, c in zip(slots, columns))}) x(k, v))'
    keys = C([['k', 'v']] * 6 + [['v', 'k'], ['k', 'v', 'g'], ['k + 1', 'v'], ['k', 'upper(v)'], ['k', 'length(v)'], ['v'], ['k % 2', 'v'], ['k', "coalesce(v, 'nothing')"], ['k', 'v', 'k * 2'], ['k', "v || g"]])
    where = [x for x in ['v IS NOT NULL'] * (R.random() < .7) + [C(["v NOT IN ('0', '1', 'none', 'x1', '')", "v <> 'none'", "v = '1'", "v IN ('x1', '3', 'true')", "v LIKE '%1%'", 'k > 0', 'k <> 1', 'g < 3', 'length(v) > 1', "v > '2'", "NOT v LIKE 'x%'", "k = 1 OR v = 'x1'", 'v IS NULL'])] * (R.random() < .5) + [listed()] * (R.random() < .4) if x]
    kinds = aggregates()
    text = f'SELECT {", ".join([f"{k} k{i}" for i, k in enumerate(keys)] + [f"{e} a{i}" for i, e in enumerate(kinds)])} FROM {source}{" WHERE " + " AND ".join(where) if where else ""} GROUP BY {", ".join(str(i + 1) for i in range(len(keys)))}'
    if R.random() < .15: text += ' HAVING count(*) > ' + C(['1', '100'])
    if R.random() < .15: text += f' ORDER BY ALL LIMIT {C([1, 5])}'
    if R.random() < .1: text = f'SELECT k0, count(*) FROM ({text}) GROUP BY 1'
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
    how = C([[], [], ['--workers', '1'], ['--without', 'share'], ['--memory', '300']])
    p = subprocess.run([BIN, '--no-init', '--stats', *how, f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z'], capture_output=True, text=True, timeout=120)
    fired += 'elements apart' in p.stdout + p.stderr
    got = sorted(g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    # DuckDB leaves out an aggregate that nothing reads, and what fails in it.
    if p.returncode and 'out of range' in p.stderr and '9223372036854775800' in q and subprocess.run([BIN, '--no-init', '--without', 'early-groups', q], capture_output=True).returncode: refused += 1; continue
    if p.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', how, q, p.stderr[:300] if p.returncode else [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:3], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused, {fired} with a grouping for each element')
sys.exit(bad > 0)
