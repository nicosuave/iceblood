"""batches.py BIN SEED N: comparisons of two text columns, `date_trunc`, `date_diff` and `date_sub` over batches of rows, join keys that go below windows, and a single MIN or MAX over joins and UNION ALL, against
DuckDB. Texts share long beginnings, end at NUL bytes or are NULL, times lie before 1970 and at the ends of units. Tables have 20,000 rows in row groups of 2,048, ordered or not."""
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb
BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); C = R.choice
T = tempfile.TemporaryDirectory(prefix='iceblood-batches-'); db = duckdb.connect(); db.execute("set timezone='UTC'"); csv.field_size_limit(1 << 30)
def text(h, few): return C([f"left('the same long beginning of all', ({h} % 34)::int) || ({h} % {few})", f"repeat('ab', ({h} % 9)::int) || chr((97 + {h} % 3)::int)", f"({h} % {few})::varchar", f"'prefix' || chr((225 + {h} % 9)::int) || ({h} % 4)", f"lpad(({h} % {few})::varchar, 13, '0')"])
tables = []
for k in range(4):
    few = C([3, 50, 5000]); f = f'{T.name}/t{k}.parquet'; null = C([0, 5, 50]); g = C([1, 3600000000]); order = C(['', 'order by a', 'order by ts', 'order by d'])
    db.execute(f"""copy (select i, (hash(i) % {C([5, 100, 4000])})::int a, case when hash(i + 1) % 100 < {null} then null else {text('hash(i + 2)', few)} end s, case when hash(i + 3) % 100 < {null} then null else {text('hash(i + 4)', few)} end t,
        case when hash(i + 5) % 100 < {null} then null else timestamp '1969-12-25' + to_microseconds(((hash(i + 6) % {C([10**12, 10**15, 5 * 10**15])})::bigint - {C([0, 10**11, 10**15])}) // {g} * {g}) end ts,
        case when hash(i + 7) % 100 < {null} then null else date '1972-02-28' + (hash(i + 8) % {C([100, 40000])})::int - {C([0, 3000])} end d, ((hash(i + 9) % 2000)::int - 1000) v from range(20000) x(i) {order}) to '{f}' (row_group_size 2048)""")
    tables.append(f)
UNIT = ['microsecond', 'millisecond', 'second', 'minute', 'hour', 'day', 'week', 'month', 'quarter', 'year', 'decade', 'century', 'isoyear']
def time(x=''): return C([f'{x}ts', f'{x}ts', f'{x}d', f"{x}ts + interval '{C([1, 59, 86399])} seconds'", C(["timestamp '1970-01-01'", "date '2000-02-29'", "timestamp '1969-12-31 23:59:59.999999'"])])
def query():
    a, b = C(tables), C(tables); kind = R.randrange(8); op = C(['=', '<', '<=', '>', '>=', '<>', 'is distinct from', 'is not distinct from'])
    if kind == 0: return f"select count(*), sum(i), count(s {op} t) from '{a}' where s {op} t"
    if kind == 1: j = C(['', 'left', 'semi', 'anti']); return f"select count(*), sum(x.i){', sum(y.i)' * (j in ('', 'left'))} from '{a}' x {j} join '{b}' y on x.a = y.a and x.{C('st')} {op} y.{C('st')} where x.i < 3000"
    if kind == 2: u = C(UNIT); return f"select date_trunc('{u}', {time()})::varchar x, count(*), min(i) from '{a}' group by 1"
    if kind == 3: u = C(UNIT); return f"select {C(['date_diff', 'date_sub'])}('{u}', {time()}, {time()}) x, count(*), sum(i) from '{a}' where v > {R.randrange(-1000, 900)} group by 1"
    if kind == 4: return f"select w.a, w.r, w.i from (select *, {C(['row_number()', 'sum(v)', 'max(s)', 'lag(v)', 'count(*)'])} over (partition by a{C(['', ', v % 3'])} order by i) r from '{a}') w {C(['', 'semi', ''])} join (select distinct a from '{b}' where v {C('<>')} {R.randrange(-990, 990)} and a < {C([3, 40])}) k on w.a = k.a where w.i % 7 = 0"
    if kind == 5: g = C(['min', 'max']); x = C(['v', 'd', 'ts', 'i', 's']); return f"select {g}(x.{x})::varchar from '{a}' x join '{b}' y on x.a = y.a and x.v {C(['<', '>', '='])} y.v {C(['', f'where y.v > {R.randrange(0, 1000)}', 'where x.s < y.t'])}"
    if kind == 6: g = C(['min', 'max']); x = C(['v', 'd', 'ts', 's']); return f"select {g}(x)::varchar from (select {x} x from '{a}' where v {C('<>')} {R.randrange(-1000, 1000)} union all select {x} from '{b}' {C(['', 'where v < -980', 'where false'])})"
    x = C(['a', 'v', 'd', 's']); g = C(['asc', 'desc']); return f"select k::varchar, count(*), sum(i) from (select {x} k, i from '{a}' union all select {x}, i from '{b}' where v > {R.randrange(-1000, 1000)}) where k is not null group by k order by k {g} limit {C([1, 5, 40])}"
def shown(v): return 'NULL' if v is None else str(v)
def ours(q):
    how = C([[], [], ['--workers', '1'], ['--memory', '20']])
    p = subprocess.run([BIN, '--no-init', *how, q], capture_output=True, text=True, timeout=60)
    return p.stderr.strip()[-200:] if p.returncode else sorted(list(csv.reader(io.StringIO(p.stdout)))[1:])
asked = []; both = theirs = alone = bad = 0
for _ in range(N):
    q = query()
    try: asked.append((q, sorted([shown(v) for v in r] for r in db.execute(q).fetchall())))
    except duckdb.Error as e: asked.append((q, str(e)[:150]))
with ThreadPoolExecutor(2) as pool:
    for (q, want), got in zip(asked, pool.map(lambda a: ours(a[0]), asked)):
        if isinstance(want, str): both += isinstance(got, str); theirs += not isinstance(got, str)
        elif isinstance(got, str): alone += 1; print('ONLY US', q.replace(T.name, 'T'), '\n   ', got)
        elif want != got: bad += 1; print('BAD', q.replace(T.name, 'T'), len(want), len(got), 'DuckDB', [w for w in want if w not in got][:2], 'ours', [g for g in got if g not in want][:2])
print(f'{SEED}: {N} queries, {both} refused by both, {theirs} only by DuckDB, {alone} only by us, {bad} bad'); sys.exit(bad > 0)
