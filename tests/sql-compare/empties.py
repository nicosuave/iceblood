# empties.py BIN SEED N: random nested queries in which some relations have no rows by their text alone (LIMIT 0, WHERE false,
# CTEs and scalar subqueries over those), for pkg/engine/empty.blood. Compared with DuckDB, with and without `--without empty`,
# over the tables of mk.py. Ends by checking that nothing of a table which only such a relation reads is fetched.
from place import TESTS
import csv, io, random, subprocess, sys, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
TABLES = ['t1', 't2', 't3', 't5']
for t in TABLES: db.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
ctes = []


def base():
    if ctes and R.random() < .35: return f'select id, g, s from {R.choice(ctes)}'
    return f'select id, g, s from {R.choice(TABLES)} where id < {R.randrange(1, 60)}'


def nothing(d):
    x = rel(d + 1)
    return R.choice([f'select id, g, s from ({x}) z limit 0', f'select id, g, s from ({x}) z order by id limit 0 offset 3', f'select id, g, s from ({x}) z where false',
                     f'select id, g, s from ({x}) z where 1 = 0 and g > 2', f'select id, g, s from ({x}) z where g > 1 and null'])


def scalar(d):
    """A subquery's value, or whether it has rows."""
    x = nothing(d) if R.random() < .6 else rel(d + 1)
    return R.choice([f'(select max(g) from ({x}) y) is null', f'(select g from ({x}) y order by id, g, s limit 1) > 2', f'exists (select 1 from ({x}) y)', f'not exists (select 1 from ({x}) y)',
                     f'(select count(*) from ({x}) y) = 0', f'g < (select count(*) from ({x}) y)', f'coalesce((select min(id) from ({x}) y), 7) > g'])


def match(d):
    x = nothing(d) if R.random() < .6 else rel(d + 1)
    return R.choice([f'z.g in (select g from ({x}) y)', f'z.g not in (select g from ({x}) y)', f'exists (select 1 from ({x}) y where y.g = z.g)', f'not exists (select 1 from ({x}) y where y.id = z.g)',
                     f'(z.g in (select g from ({x}) y) or z.id < 9)', f'(z.g not in (select g from ({x}) y)) is null', f'(select count(*) from ({x}) y where y.g = z.g) = 0'])


def rel(d=0):
    if d > 3: return base()
    k = R.randrange(13)
    if k < 2: return base()
    if k < 4: return nothing(d)
    if k < 6:
        l, r = R.choice([(rel(d + 1), rel(d + 1)), (rel(d + 1), nothing(d)), (nothing(d), rel(d + 1))])
        how = R.choice(['join', 'left join', 'right join', 'full join', 'left join', 'full join'])
        # DuckDB 2.0.1 loses rows in some RIGHT and FULL ones, or hangs. asof.py checks those.
        if R.random() < .2:
            return f'select coalesce(a.id, -1) id, b.g g, coalesce(a.s, b.s) s from ({l}) a asof {R.choice(["join", "left join"])} ({r}) b on a.g = b.g and a.id >= b.id'
        on = R.choice(['a.g = b.id', 'a.id = b.id', 'a.id = b.id and a.g > 1', 'a.id = b.id and b.g < 3', 'a.id = b.id and false'])
        return f'select coalesce(a.id, -1) id, b.g g, coalesce(a.s, b.s) s from ({l}) a {how} ({r}) b on {on}'
    if k == 6: return f'select a.id, a.g, a.s from ({rel(d + 1)}) a {R.choice(["semi join", "anti join"])} ({R.choice([rel, nothing])(d + 1)}) b on a.g = b.g'
    if k == 7:
        how = R.choice(['union all', 'union all', 'union all', 'union', 'intersect', 'intersect all', 'except', 'except all'])
        parts = [R.choice([rel, rel, nothing])(d + 1) for _ in range(R.choice([2, 2, 3]))]
        return f' {how} '.join(f'(select id, g, s from ({p}) u{i})' for i, p in enumerate(parts))
    if k == 8: return f'select max(id) id, g, min(s) s from ({rel(d + 1)}) z group by {R.choice(["g", "g", "all", "rollup (g)", "grouping sets ((g), ())", "cube (g)", "grouping sets ((g), (g))"])}'
    if k == 9: return f'select count(*) id, sum(g)::bigint g, max(s) s from ({rel(d + 1)}) z' + R.choice(['', ' having count(*) = 0', ' having false'])
    if k == 10: return f'select row_number() over (order by id, g, s) id, g, s from ({rel(d + 1)}) z'
    if k == 11: return f'select id, g, s from ({rel(d + 1)}) z where {R.choice([scalar, match, match])(d)}'
    return f'select distinct id, g, s from ({rel(d + 1)}) z'


def query():
    ctes.clear()
    named = []
    for i in range(R.choice([0, 0, 1, 2])):
        named.append(f'w{i} as ({R.choice([rel, nothing])(1)})')
        ctes.append(f'w{i}')
    q = ('with ' + ', '.join(named) + ' ' if named else '')
    if R.random() < .1:
        ctes.clear()
        return f'with recursive r(id, g) as (select id, g from ({R.choice([rel, nothing])(2)}) b union {R.choice(["all ", ""])}select id + 1, g from r where id < 9 and {R.choice(["true", "true", "false"])}) select id, g, null::varchar s from r'
    return q + rel()


def ice(q, *more):
    r = subprocess.run([BIN, '--folder', f'{TESTS}/fuzz/lake', *more, q], capture_output=True, text=True, timeout=60)
    if r.returncode: return r.stderr[:300]
    return sorted(tuple(x) for x in list(csv.reader(io.StringIO('\n'.join(l for l in r.stdout.split('\n') if not l.startswith('time_us')))))[1:] if x)


bad = refused = empty = 0
for i in range(N):
    q = query()
    try: want = sorted(tuple('NULL' if v is None else str(v) for v in r) for r in db.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; continue
    empty += not want
    for more in [], ['--without', 'empty']:
        got = ice(q, *more)
        if got != want: bad += 1; print('BAD', more, q, '\n  got ', str(got)[:300], '\n  want', str(want)[:300])
# Rewrites can put a NULL literal on the left of IN: unknown if the list has rows.
for t, c in ('bigint', 'g'), ('varchar', 's'):
    for neg in '', 'not ':
        for rows in 'true', f'{c} is not null', 'id < 0':
            q = f'select z.v {neg}in (select {c} from t2 where {rows}) x, count(*) from (select null::{t} v from t5) z group by 1'
            want = [tuple('NULL' if v is None else str(v).lower() for v in r) for r in db.execute(q).fetchall()]
            if ice(q) != want: bad += 1; print('BAD', q, ice(q), want)
for q in ['select count(*) from t1 a join (select id from t2 limit 0) b on a.id = b.id', 'select a.id from t1 a join (select id from t2 where false) b on a.id = b.id union all select id from t3 limit 0',
          'with w as (select * from t1 limit 0) select w.id, x.id from w full join (select id from w) x on w.id = x.id', 'select id from t1 where id > (select id from t2 limit 0)']:
    plan = subprocess.run([BIN, '--folder', f'{TESTS}/fuzz/lake', 'explain ' + q], capture_output=True, text=True).stdout
    if 'scan' in plan.lower(): bad += 1; print('BAD still scans', q, plan)
print(f'{N} queries, {refused} refused by DuckDB, {empty} without rows, {bad} bad')
sys.exit(bad > 0)
