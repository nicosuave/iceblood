# kept_tables.py BIN SEED N: random queries whose branches (UNION ALL, joined groupings, CTEs) join several fact tables to the same
# small tables, which may be filtered, read for a filter only, or joined twice, with nulls and unmatched values in the keys. Checked
# against DuckDB with and without `--without share`. For `take_kept` in pkg/engine/steps.blood. Ends by saying how many queries read
# a small table from memory. Needs duckdb.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-kept-')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
C.execute("create table days as select i::int d, (i // 7)::int as week from range(1500) r(i)")
C.execute("""create table items as select i::int id, 'n' || (i // 2) as name, case when random() < .05 then null else (random() * 40)::int end brand from range(150000) r(i)""")
for t, n in ('sales', 900000), ('returns', 90000), ('web', 300000):
    C.execute(f"""create table {t} as select case when random() < .02 then null else (random() * 1600)::int end d, case when random() < .02 then null else (random() * 155000)::int end item, (random() * 50)::int qty from range({n})""")
for t in 'days', 'items', 'sales', 'returns', 'web': C.execute(f"copy {t} to '{T}/{t}.parquet' (row_group_size 60000)")


# Little is known of how many days those are, so the largest fact table has all items read first.
WEEKS = 'x.d in (select d from days where week in (select week from days where d in (7, 400, 900)))'


def query():
    common = R.choice(['', '', 'i.brand < 30', 'i.brand = 7', "i.name >= 'n4'"])
    n, plain_first = R.choice([2, 2, 3, 4]), R.random() < .6

    def side(k):
        nonlocal plain_first
        first, plain_first = plain_first, False
        if first: return f'select {k} k, count(*) n, sum(t.qty) s from sales t, items i where t.item = i.id group by 1'
        t = R.choice(['sales', 'returns', 'web'])
        on = R.choice(['t.item = i.id', 't.item = i.id', 't.item = i.id', 't.qty = i.brand and t.item = i.id'])
        where = [on]
        if common and R.random() < .8: where.append(common)
        tables = f'{t} t, items i'
        if R.random() < .7:
            tables += ', days x'
            where += ['t.d = x.d', R.choice([WEEKS, WEEKS, WEEKS, f'x.week = {R.choice([3, 50])}', f'x.d < {R.choice([5, 100, 900])}', f'x.d in (select d from days where week in ({R.choice(["3, 9", "50"])}))'])]
        if R.random() < .2: where.append(f't.item in (select id from items where brand < {R.choice([2, 20])})')
        if R.random() < .15: where.append(f'not exists (select 1 from returns z where z.item = i.id and z.qty < 9)')
        return f'select {k} k, count(*) n, sum(t.qty) s from {tables} where {" and ".join(where)} group by 1'
    key = R.choice(['i.name', 'i.name', 'i.id', 'i.brand', 't.item'])
    k = R.randrange(3)
    if k == 0: return ' union all '.join(f'select {i} b, count(*), sum(n), sum(s) from ({side(key)})' for i in range(n))
    if k == 1: return f'select count(*), sum(a0.n), sum(a{n - 1}.s) from ({side(key)}) a0 ' + ' '.join(f'{R.choice(["join", "join", "left join", "full join"])} ({side(key)}) a{i} on a{i}.k = a0.k' for i in range(1, n))
    return 'with ' + ', '.join(f'c{i} as ({side(key)})' for i in range(n)) + ' select c0.k, c0.n, ' + f'c{n - 1}.s from ' + ', '.join(f'c{i}' for i in range(n)) + ' where ' + ' and '.join(f'c0.k = c{i}.k' for i in range(1, n)) + ' order by all limit 50'


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


files = lambda q: re.sub(r'(\bfrom|\bjoin|,) (days|items|sales|returns|web)\b', lambda m: f"{m[1]} '{T}/{m[2]}.parquet'", q)
os.mkdir(T + '/none')
bad = refused = shared = 0
for i in range(N):
    q = query()
    try: want = sorted([plain(v) for v in x] for x in C.execute(q).fetchall())
    except duckdb.Error: refused += 1; continue
    for more in ['--stats'], ['--without', 'share']:
        r = subprocess.run([BIN, '--folder', T + '/none', *more, files(q)], capture_output=True, text=True, timeout=120)
        shared += re.search(r'takes the rows kept before', r.stdout + r.stderr) is not None
        got = 'failed: ' + r.stderr[:300] if r.returncode else sorted([plain(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout.split('time_us')[0])))[1:] if x)
        if got != want: bad += 1; print('BAD', more, files(q), '\n  got ', str(got)[:300], '\n  want', str(want)[:300], flush=True)
print(f'{N} queries, {refused} refused by DuckDB, {shared} read a small table from memory, {bad} bad')
sys.exit(bad > 0)
