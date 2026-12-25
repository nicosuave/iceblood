# group_totals.py BIN SEED N: random groupings of a table or a join, compared in HAVING, in the select list or in a filter around them with a
# subquery's total over the same rows, or over rows that differ in a filter, a join or a kind of aggregate. With nulls,
# empty inputs, filtered and distinct aggregates and values of four types, checked against DuckDB with and without
# `--without fuse`. For pkg/engine/totals.blood. Needs duckdb.
import collections, os, random, shutil, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-totals-')
C = duckdb.connect()
C.execute(f"""copy (select i id, case when i % 13 > 0 then i * 7 % 400 end a, 'g' || i * 7 % 60 b, i % 11 c, (i * 31 % 1000)::decimal(9, 2) / 4 x,
    (i * 13 % 997)::decimal(12, 2) z, case when i % 5 > 0 then i * 17 % 301 end y, (i % 64) / 8.0::double e from range(20000) r(i)) to '{T}/t.parquet' (row_group_size 4096)""")
C.execute(f"copy (select i k, i % 4 r, 'n' || i % 3 n from range(9) r(i)) to '{T}/u.parquet'")
C.execute(f"copy (select i r, 'r' || i % 2 m from range(3) r(i)) to '{T}/w.parquet'")
os.mkdir(T + '/none')
VALUES = ['y', 'z', 'e', 'z * y', 'y + 1', 'id', 'c']


def rows():
    return R.choice(['t', 't', 't join u on t.c = u.k', "t join u on t.c = u.k join w on u.r = w.r and w.m = 'r1'", 't left join u on t.c = u.k', 't where c in (select k from u where r = 2)',
                     't where exists (select 1 from u where u.k = t.c and u.r > 0)', 't where c < 5', 't where id < 0', '(select a, b, c, id, x, z, y + 0 y, e from t where c > 3) t'])


def agg():
    v = R.choice(VALUES)
    a = R.choice(['sum({})', 'sum({})', 'count({})', 'count(*)', 'min({})', 'max({})', 'avg({})', 'count(distinct {})', 'min(distinct {})']).format(v)
    return a + (f' filter (c > {R.randrange(4)})' if R.random() < .12 else '')


def query():
    f, key = rows(), R.choice(['a', 'b', 'a, b', 'a % 7', 'c'])
    aggs = [agg() for _ in range(R.choice([1, 1, 2, 3]))]
    mine = R.choice(aggs)
    # The total is mostly the same aggregate over the same rows.
    total, over = mine if R.random() < .85 else agg(), f if R.random() < .85 else rows()
    scale = R.choice(['', ' * 0.01', ' * 0.001', ' / 100', ' - 3'])
    sub = f'(select {total}{scale} from {over})'
    keys = ', '.join(f'{k} k{i}' for i, k in enumerate(key.split(', ')))
    shown = ', '.join(f'{a} v{i}' for i, a in enumerate(aggs))
    v = aggs.index(mine)
    op = R.choice(['>', '>', '<', '<>'])
    return R.choice([
        f'select {keys}, {shown} from {f} group by {key} having {mine} {op} {sub}',
        f'select {keys}, {shown} from {f} group by {key} having {mine} {op} {sub} and count(*) > 2 order by 1, 2 limit 7',
        f'select * from (select {keys}, {shown} from {f} group by {key}) g where v{v} {op} {sub}',
        f'select g.*, {sub} s, (select {total} from {over}) s2 from (select {keys}, {shown} from {f} group by {key}) g',
        f'with g as (select {keys}, {shown} from {f} group by {key}) select k0, v{v}, {sub} from g where k0 is not null',
        f'with g as (select {keys}, {shown} from {f} group by {key}) select g.k0, v{v} from g join u on g.k0::varchar = u.k::varchar where v{v} {op} {sub}',
    ])


def files(q):
    for t in 'tuw': q = q.replace(f'from {t} ', f"from '{T}/{t}.parquet' {t} ").replace(f'from {t})', f"from '{T}/{t}.parquet' {t})").replace(f'join {t} ', f"join '{T}/{t}.parquet' {t} ")
    return q


show = lambda v: format(float(v), '.9g') if isinstance(v, (int, float)) or hasattr(v, 'as_tuple') else v
count = lambda rows: collections.Counter(tuple(map(show, x)) for x in rows)
bad, shared, skipped = 0, 0, 0
try:
    for i in range(N):
        q = files(query() + ' ')
        try: want = C.execute(q).fetchall()
        except duckdb.Error: skipped += 1; continue
        plans = [subprocess.run([BIN, '--folder', T + '/none', '--explain', *more, q], capture_output=True, text=True).stdout for more in ([], ['--without', 'fuse'])]
        shared += plans[0] != plans[1]
        for more in [], ['--without', 'fuse']:
            out = f'{T}/out.parquet'
            r = subprocess.run([BIN, '--folder', T + '/none', *more, f"copy ({q}) to '{out}' (format parquet)"], capture_output=True, text=True, timeout=120)
            got = C.execute(f"select * from '{out}'").fetchall() if r.returncode == 0 else None
            if got is None or count(got) != count(want):
                bad += 1
                print('DIFFERENT', more, r.stderr[-300:] if got is None else (len(got), len(want)), '\n', q)
            if os.path.exists(out): os.remove(out)
finally:
    shutil.rmtree(T)
print(f'{N} queries, {shared} with a total from the groups, {skipped} refused by DuckDB, {bad} bad')
sys.exit(bad > 0)
