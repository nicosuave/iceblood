# grouping_levels.py BIN SEED N: random WITH queries over a table or a join that two to five places group, by keys that include each
# other, are the same or aren't, with columns, expressions, nulls, filtered and distinct aggregates, HAVING, joins between
# the groupings and empty inputs, checked against DuckDB with and without `--without fuse`. For pkg/engine/levels_fused.blood. Needs duckdb.
import collections, os, random, shutil, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-levels-')
C = duckdb.connect()
C.execute(f"""copy (select i id, case when i % 13 > 0 then i * 7 % 40 end a, case when i % 17 > 0 then 'g' || (i * 7 % 40) % 6 end b, i % 11 c, (i * 31 % 1000)::decimal(9, 2) / 4 x,
    case when i % 5 > 0 then i * 17 % 301 end y, date '2024-01-01' + (i % 60)::int d from range(20000) r(i)) to '{T}/t.parquet' (row_group_size 4096)""")
C.execute(f"copy (select i k, 'n' || i % 3 n from range(9) r(i)) to '{T}/u.parquet'")
os.mkdir(T + '/none')
KEYS = ['a', 'b', 'c', 'd', 'n', 'a % 5', "coalesce(b, 'none')", "date_trunc('month', d)", 'c > 5']
AGGS = ['count(*)', 'count(y)', 'sum(x)', 'sum(y)', 'min(b)', 'max(d)', 'min(y)', 'avg(y)', 'sum(y) filter (c > 3)', 'count(*) filter (b is null)', 'max(x + y)', 'sum(case when c = 2 then x end)']


def grouping(keys):
    aggs = R.sample(AGGS, R.randrange(1, 4))
    if R.random() < .06: aggs.append(R.choice(['count(distinct y)', "string_agg(distinct b, ',' order by b)"]))
    q = 'select ' + ', '.join([f'{k} k{i}' for i, k in enumerate(keys)] + [f'{a} v{i}' for i, a in enumerate(aggs)]) + ' from j'
    if R.random() < .08: q += f' where c <> {R.randrange(11)}'
    if keys: q += ' group by ' + ', '.join(keys)
    if keys and R.random() < .15: q += ' having count(*) > 40'
    return q, len(keys), len(aggs)


def query():
    n = R.choice(['', ' where id < 0', ' where c < 8', " where b = 'g1'"])
    j = f"select t.*, u.n from t {R.choice(['join', 'join', 'left join'])} u on t.c = u.k{n}"
    top = R.sample(KEYS, R.randrange(1, 4))
    reads = [grouping(top)] + [grouping(R.choice([lambda: R.sample(top, R.randrange(1, len(top) + 1)), lambda: R.sample(top, R.randrange(0, len(top) + 1)), lambda: R.sample(KEYS, 1)])()) for _ in range(R.choice([1, 1, 1, 2, 3, 4]))]
    R.shuffle(reads)
    named = ', '.join(f'g{i} as ({q})' for i, (q, _, _) in enumerate(reads))
    if R.random() < .5:
        return f'with j as ({j}), {named} ' + ' union all '.join(f"select {i} g, " + ', '.join([f'k{k}::varchar' if k < ks else 'null' for k in range(3)] + [f'try_cast(v{a}::varchar as double)' if a < vs else 'null' for a in range(4)]) + f' from g{i}' for i, (_, ks, vs) in enumerate(reads))
    on = 'g0.v0::varchar = g1.v0::varchar' if not reads[0][1] or not reads[1][1] else 'g0.k0::varchar is not distinct from g1.k0::varchar'
    return f"with j as ({j}), {named} select g0.*, g1.* from g0 {R.choice(['join', 'left join', 'full join'])} g1 on {on}" + ''.join(f' cross join (select count(*) c{i}, max(v0::varchar) m{i} from g{i}) h{i}' for i in range(2, len(reads)))


files = lambda q: q.replace('from t ', f"from '{T}/t.parquet' t ").replace('join u ', f"join '{T}/u.parquet' u ")
show = lambda v: format(v, '.9g') if isinstance(v, float) else v
bad, fused = 0, 0
try:
    for i in range(N):
        q = files(query())
        want = C.execute(q).fetchall()
        plans = [subprocess.run([BIN, '--folder', T + '/none', '--explain', *more, q], capture_output=True, text=True).stdout for more in ([], ['--without', 'fuse'])]
        fused += plans[0] != plans[1]
        for more in [], ['--without', 'fuse']:
            out = f'{T}/out.parquet'
            r = subprocess.run([BIN, '--folder', T + '/none', *more, f"copy ({q}) to '{out}' (format parquet)"], capture_output=True, text=True, timeout=120)
            got = C.execute(f"select * from '{out}'").fetchall() if r.returncode == 0 else None
            count = lambda rows: collections.Counter(tuple(map(show, x)) for x in rows)
            if got is None or count(got) != count(want):
                bad += 1
                print('DIFFERENT', more, r.stderr[-300:] if got is None else (len(got), len(want)), '\n', q)
            if os.path.exists(out): os.remove(out)
finally:
    shutil.rmtree(T)
print(f'{N} queries, {fused} fused, {bad} bad')
sys.exit(bad > 0)
