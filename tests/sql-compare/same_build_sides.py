# same_build_sides.py BIN SEED N: random queries whose branches (UNION ALL, joined groupings, scalar subqueries, CTEs) filter with the
# same or nearly the same uncorrelated IN, NOT IN, EXISTS and OR subqueries, nested up to three deep, with nulls in the keys. Checked
# against DuckDB with and without `--without share`. For pkg/engine/built_once.blood. Ends by saying how many queries shared a build
# side. Needs duckdb.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-sides-')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
C.execute("""create table days as select i::int d, (i // 7)::int as week, (i // 30)::int as mon, case when random() < .02 then null else i % 7 end wd from range(2000) r(i)""")
C.execute("""create table items as select i::int id, case when random() < .05 then null else (random() * 40)::int end brand, 'c' || (random() * 9)::int cat, (random() * 100)::int price from range(3000) r(i)""")
for t, n in ('sales', 60000), ('returns', 9000):
    C.execute(f"""create table {t} as select case when random() < .02 then null else (random() * 2100)::int end d, case when random() < .02 then null else (random() * 3100)::int end item, (random() * 50)::int qty from range({n})""")
for t in 'days', 'items', 'sales', 'returns': C.execute(f"copy {t} to '{T}/{t}.parquet' (row_group_size 20000)")


def days(depth):
    """A subquery with days."""
    k = R.randrange(5) if depth else R.choice([0, 1])
    if k == 0: return f'select d from days where week = {R.choice([3, 50, 51])}'
    if k == 1: return f'select d from days where d in ({R.choice(["7, 400, 900", "10, 20"])})'
    if k == 2: return f'select d from days where week in (select week from days where d in ({days(depth - 1)}))'
    if k == 3: return f'select x.d from days x join days y on x.week = y.week where y.d in ({days(depth - 1)})'
    return f'select d from days where mon = (select min(mon) from days where d in ({days(depth - 1)}))'


def items():
    return R.choice(["select id from items where cat = 'c3'", 'select brand from items where price < 3', 'select id from items where brand in (select brand from items where id < 4)',
        "select id from items where cat = 'c1' and price > 60", 'select id from items where brand not in (select brand from items where brand < 30)'])


def query():
    pool = [f'd in ({days(2)})', f'item in ({items()})', f'item not in ({items()})', f'(d in ({days(1)}) or item in ({items()}))', f'd in ({days(1)})', f'exists (select 1 from ({days(1)}) z where z.d = t.d)',
        f'not exists (select 1 from ({items()}) z(id) where z.id = t.item)', f'exists ({days(1)})']
    own = R.sample(pool, R.choice([1, 1, 2, 3]))

    def where():
        out = [x for x in own if R.random() < .85]
        if R.random() < .2: out.append(R.choice(pool))
        return ' where ' + ' and '.join(out) if out else ''

    def side(): return f'select {R.choice(["item", "qty", "d"])} k, count(*) n, sum(qty) s from {R.choice(["sales", "returns"])} t{where()} group by 1'
    n, k = R.choice([2, 2, 3, 4]), R.randrange(4)
    if k == 0: return ' union all '.join(f'select {i} b, * from ({side()})' for i in range(n))
    if k == 1: return f'select count(*), sum(a0.n), sum(a{n - 1}.s) from ({side()}) a0 ' + ' '.join(f'{R.choice(["join", "left join", "full join"])} ({side()}) a{i} on a{i}.k = a0.k' for i in range(1, n))
    if k == 2: return 'select ' + ', '.join(f'(select {R.choice(["max(s)", "count(*)"])} from ({side()}))' for _ in range(n))
    return f'with c as ({side()}), e as ({side()}) select count(*), sum(x.n), min(y.s) from c x join c y on x.k = y.k where x.k in (select k from e) or x.n > (select min(n) from e)'


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


files = lambda q: re.sub(r'\b(from|join) (days|items|sales|returns)\b', lambda m: f"{m[1]} '{T}/{m[2]}.parquet'", q)
os.mkdir(T + '/none')
bad = refused = shared = 0
for i in range(N):
    q = query()
    try: want = sorted([plain(v) for v in x] for x in C.execute(q).fetchall())
    except duckdb.Error: refused += 1; continue
    for more in ['--stats'], ['--without', 'share']:
        r = subprocess.run([BIN, '--folder', T + '/none', *more, files(q)], capture_output=True, text=True, timeout=120)
        shared += re.search(r'shared \d+ for \d+ build sides', r.stdout + r.stderr) is not None
        got = 'failed: ' + r.stderr[:300] if r.returncode else sorted([plain(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout.split('time_us')[0])))[1:] if x)
        if got != want: bad += 1; print('BAD', more, files(q), '\n  got ', str(got)[:300], '\n  want', str(want)[:300], flush=True)
print(f'{N} queries, {refused} refused by DuckDB, {shared} shared a build side, {bad} bad')
sys.exit(bad > 0)
