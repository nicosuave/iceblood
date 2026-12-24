"""steps_mk.py BUCKET QUERIES: six fact tables partitioned by day and a user dimension as Iceberg tables with s3:// paths, in
BUCKET of the simulated store (tests/remote/place.py), and twelve queries over them in the folder QUERIES, whose independent aggregates can be
scanned at the same time: joined by LEFT JOIN, FULL JOIN or JOIN on dates or user ids, scalar and correlated subqueries, UNION ALL. 30M rows,
1 minute. Time them with tests/remote/remote.py. Needs pyiceberg."""
import duckdb, os, shutil, sys
B, Q = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + '/../nested')
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.transforms import DayTransform
from place import DATA as OUT
os.makedirs(OUT + B)
os.makedirs(Q, exist_ok=True)
cat = SqlCatalog('x', uri='sqlite:///:memory:', warehouse=f's3://{B}', **{'py-io-impl': 'mapio.MapIO'})
cat.create_namespace('m')
db = duckdb.connect()
db.execute('select setseed(0.5)').fetchall()


def table(name, sql, by_day):
    rows = db.sql(sql).to_arrow_table()
    t = cat.create_table(f'm.{name}', rows.schema, location=f's3://{B}/{name}', properties={'write.parquet.compression-codec': 'zstd', 'write.parquet.row-group-limit': '200000'})
    if by_day:
        with t.update_spec() as u: u.add_field('ts', DayTransform(), 'ts_day')
    t.append(rows)
    shutil.copy(OUT + cat.load_table(f'm.{name}').metadata_location[5:], f'{OUT}{B}/{name}/metadata/v1.metadata.json')
    with open(f'{OUT}{B}/{name}/metadata/version-hint.text', 'w') as f: f.write('1')


table('users', "select i id, (random() * 50)::int country, 'plan_' || (i % 7) plan, timestamp '2025-01-01' + to_seconds((random() * 25000000)::bigint) created from range(400000) t(i)", False)
for k, n in enumerate([6, 4, 4, 5, 3, 8]):
    table(f'f{k}', f"select i id, (random() * 400000)::bigint user_id, timestamp '2025-11-01' + to_microseconds((random() * 20 * 86400 * 1e6)::bigint) ts, (random() * 30)::int kind, round(random() * 100, 2)::double amount, 'v' || (random() * 3000)::int ref, hash(i)::varchar note from range({n * 1000000}) t(i)", True)

# Amounts are added up as whole cents, so that the order of the rows can't change an answer.
DAYS = "f.ts >= timestamp '2025-11-05' and f.ts < timestamp '2025-11-12'"
CENTS = 'sum(cast(f.amount * 100 as bigint))'


def grouped(n, key, users='users', less=25, value=CENTS):
    return ', '.join(f'c{i} as (select {key} k, count(*) n, {value} v from f{i} f join {users} u on u.id = f.user_id where {DAYS} and u.country < {less} group by 1)' for i in range(n))


def joined(how, first, n, start):
    key = f'{first.split()[-1]}.id' if start else 'c0.k'
    return first + ''.join(f' {how} c{i} on c{i}.k = {key}' for i in range(0 if start else 1, n))


DAY = 'cast(f.ts as date)'
sums = lambda n: ', '.join(f'sum(c{i}.v) v{i}' for i in range(n))
one = lambda i: f'select {CENTS} from f{i} f join users u on u.id = f.user_id where {DAYS} and u.country < 25'
queries = {
    'a_days_left': f'with {grouped(4, DAY)} select c0.k, c0.n, c0.v, c1.v, c2.v, c3.v from {joined("left join", "c0", 4, 0)} order by 1',
    'b_days_full': f'with {grouped(4, DAY)} select coalesce(c0.k, c1.k, c2.k, c3.k) d, c0.v, c1.v, c2.v, c3.v from {joined("full join", "c0", 4, 0)} order by 1',
    'c_users_left': f"with {grouped(4, 'f.user_id')} select u.country, count(*) n, {sums(4)} from {joined('left join', 'users u', 4, 1)} where u.plan = 'plan_3' group by 1 order by 1",
    'd_users_inner': f"with {grouped(4, 'f.user_id')} select c0.k % 10 g, count(*) n, {sums(4)} from {joined('join', 'c0', 4, 0)} group by 1 order by 1",
    'e_scalars': 'select ' + ', '.join(f'({one(i)}) v{i}' for i in range(4)),
    'f_union': ' union all '.join(f"select 'f{i}' src, {DAY} d, {CENTS} v from f{i} f join users u on u.id = f.user_id where {DAYS} and u.country < 25 group by 1, 2" for i in range(4)) + ' order by 1, 2',
    'g_cohort': f"with cohort as (select id, country from users where created >= timestamp '2025-08-01' and plan = 'plan_3'), {grouped(5, 'f.user_id', 'cohort', 40)} select u.country, count(*) n, {sums(5)} from {joined('left join', 'cohort u', 5, 1)} group by 1 order by 1",
    'h_first_event': 'with firsts as (select user_id id, min(ts) t0 from f4 where kind = 3 group by 1), ' + ', '.join(f'c{i} as (select f.user_id k, {CENTS} v from f{i} f join firsts x on x.id = f.user_id and f.ts >= x.t0 where {DAYS} group by 1)' for i in range(4)) + f" select cast(x.t0 as date) d, count(*) n, {sums(4)} from {joined('left join', 'firsts x', 4, 1)} group by 1 order by 1",
    'i_distinct': f"with {grouped(4, DAY, value='count(distinct f.user_id)')} select c0.k, c0.v, c1.v, c2.v, c3.v from {joined('left join', 'c0', 4, 0)} order by 1",
    'j_extremes': f"select (select max(created) from users) a, (select max(ts) from f4) b, (select min(ts) from f3) c, (select count(distinct user_id) from f0 where {DAYS.replace('f.', '')} and note like '99%') d",
    'k_correlated': "select u.id, " + ', '.join(f'(select count(*) from f{i} f where f.user_id = u.id) n{i}' for i in range(4)) + " from users u left join f5 x on x.id = u.id where not coalesce(x.kind < 9, false) and u.plan = 'plan_3' and u.country = 7 and u.id not in (select user_id from f4 where kind = 3 and amount < 1) order by 1",
    'l_last_days': f"with a as (select {DAY} d, count(distinct f.user_id) n from f1 f where {DAYS} group by 1), z as (select max(d) m from a where n > 1000), b as (select {DAY} d, {CENTS} v from f0 f where {DAYS} group by 1) select a.d, a.n, b.v from a join z on a.d > z.m - 5 left join b on b.d = a.d order by 1",
}
for name, sql in queries.items():
    with open(f'{Q}/{name}.sql', 'w') as f: f.write(sql + '\n')
