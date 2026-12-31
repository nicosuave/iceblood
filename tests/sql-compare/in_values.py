# in_values.py BIN SEED N: random `x [NOT] IN (SELECT ..)` as a value, in WHERE, in CASE and under OR, with nulls on either side, by one
# or two columns, correlated by equality, by a range or not at all, over sets that may be empty or literal rows, against DuckDB. For bind_in_query in
# pkg/engine/subquery.blood and pkg/engine/listed_rows.blood. Needs duckdb.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-in-')
os.mkdir(T + '/none')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
C.execute("""create table a as select i id, case when random() < .1 then null else (random() * 30)::int end x, case when random() < .1 then null else (random() * 8)::int end g, (random() * 5)::int h,
    case when random() < .1 then null else 's' || (random() * 20)::int end s from range(400) t(i)""")
# Groups of `b` without nulls in `x`, with some, with nothing else, and values of `g` in `a` without a row here.
C.execute("""create table b as select i id, case when g = 2 or g = 3 and random() < .3 then null else (random() * 60)::int end x, case when random() < .05 then null else g end g, (random() * 5)::int h,
    case when g = 2 or g = 4 and random() < .3 then null else 's' || (random() * 40)::int end s from (select i, (random() * 5)::int g from range(150) t(i))""")
for t in 'ab': C.execute(f"copy {t} to '{T}/{t}.parquet'")


def member():
    on = R.sample(['b.g = a.g', 'b.h = a.h', 'b.g is not distinct from a.g', 'b.h > a.h', 'b.g + 1 = a.h', 'a.id % 3 = 0', 'b.g = a.g and b.h = a.h'], R.choice([0, 0, 1, 1, 1, 2]))
    on += R.sample(['b.x < 20', 'b.x is not null', 'b.g = 2', 'b.id < 0', 'b.id % 2 = 0', 'b.g = 9'], R.choice([0, 0, 0, 1]))
    left, right = R.choice([('a.x', 'b.x')] * 4 + [('a.s', 'b.s')] * 2 + [('null', 'b.x'), ('a.x', 'null::int'), ('a.x + a.h', 'b.x + b.h'), ('7', 'b.x'), ('(a.x, a.h)', 'b.x, b.h'), ('(a.x, a.s)', 'b.x, b.s'), ('a.x::bigint', 'b.x')])
    if R.random() < .3:
        text = R.random() < .3
        values = [R.choice(["'s1'", "'s4'", "'s19'", "'zz'"] + ['null'] * (R.random() < .3)) if text else str(R.choice([1, 2, 5, 9, 30, 99] + ['null'] * (R.random() < .3))) for _ in range(R.choice([1, 2, 5, 20]))]
        x = 'a.s' if text else R.choice(['a.x', 'a.x', 'a.x + a.h', 'a.x::bigint', 'a.g'])
        known = f"(values {', '.join(f'({v})' for v in values)}) v(y){R.choice([''] * 4 + [' where y is not null', ' where false'])}"
        return R.choice([f'{x} in (select y from {known})', f'{x} not in (select y from {known})', f'{x} not in (select y from {known})', f"{R.choice(['', 'not '])}exists (select 1 from (select y from {known}) where y = {x})"])
    rows = f"from b{' where ' + ' and '.join(on) if on else ''}"
    # A grouped, distinct or limited set stays whole.
    set_ = R.choice([f'select {right} {rows}'] * 6 + [f'select distinct {right} {rows}'] + ([f'select max(b.x) {rows}', f'select max(b.x) {rows} group by b.h'] if left == 'a.x' and right == 'b.x' else []))
    return f"{left} {R.choice(['in', 'not in', 'not in'])} ({set_})"


def query():
    m = member()
    return R.choice([f'select id, {m} from a', f'select id from a where {m}', f'select id from a where ({m}) is null', f'select id, case when {m} then 1 when not ({m}) then 0 end from a', f'select id from a where {m} or a.h = 2',
                     f'select id from a where not ({m}) and a.g < 6', f'select g, count(*), count(*) filter (where {m}) from a group by g', f'select id, ({m}) and ({member()}) from a', f'select id, ({m}) or ({member()}) from a where {member()}']) + ' order by 1'


bad = refused = 0
for i in range(N):
    q = query()
    try: want = C.execute(q).fetchall()
    except duckdb.Error: refused += 1; continue
    want = [tuple('NULL' if v is None else str(v).lower() for v in x) for x in want]
    # Half of the queries read a CTE instead of the table, so that the set is shared already.
    sql = re.sub(r'(?<!distinct )from ([ab])\b', lambda m: f"from '{T}/{m[1]}.parquet' {m[1]}", q)
    if R.random() < .3: sql = f"with b as (from '{T}/b.parquet' where id >= 0) " + re.sub(r'(?<!distinct )from a\b', f"from '{T}/a.parquet' a", q)
    p = subprocess.run([BIN, '--folder', T + '/none', '--workers', str(R.choice([1, 4])), sql], capture_output=True, text=True, timeout=120)
    got = [tuple(x) for x in list(csv.reader(io.StringIO(p.stdout)))[1:] if x and not x[0].startswith('time_us')]
    if p.returncode or sorted(got) != sorted(want): bad += 1; print('BAD', q, [x for x in zip(sorted(got), sorted(want)) if x[0] != x[1]][:2], len(got), len(want), p.stderr[-300:], flush=True)
print(f'{seed}: {N} queries, {refused} refused by DuckDB, {bad} bad')
sys.exit(bad > 0 or refused > N / 5)
