# readers_first.py BIN SEED N: two to four queries, below UNION ALL, joins or as subqueries, that each join a CTE's grouping to filtered
# facts of their own, by equal or different columns and by inner, left, semi and anti joins, some without a join that could
# go first. Checked against DuckDB with and without `--without split-unions`. For pkg/engine/readers_first.blood. Needs duckdb.
import collections, os, random, re, shutil, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-readers-')
C = duckdb.connect()
C.execute(f"""copy (select case when i % 17 > 0 then i * 7 % 3001 end a, 'g' || i * 7 % 907 b, i % 11 c, (i * 31 % 1000)::decimal(9, 2) / 4 x, i * 13 % 997 y
    from range(60000) r(i)) to '{T}/t.parquet' (row_group_size 8192)""")
for name, n, k in ('f', 9000, 11), ('h', 4000, 29):
    C.execute(f"""copy (select case when i % 19 > 0 then i * {k} % 3500 end a, 'g' || i * {k} % 1100 b, i % 100 d, (i % 90)::decimal(9, 2) p, (i * {k} % 3500)::int e
        from range({n}) r(i)) to '{T}/{name}.parquet'""")
C.execute(f"copy (select i d, i % 10 m, i % 4 q from range(100) r(i)) to '{T}/w.parquet'")
os.mkdir(T + '/none')


def cte():
    keys = R.choice(['a', 'a', 'b', 'a, b', 'a, c'])
    rows = R.choice(['t', 't', 't where c < 9', 't join w on t.c = w.d', 't join w on t.c = w.d and w.q < 3'])
    having = R.choice(['', '', ' having sum(y) > 500', ' having count(*) > 19'])
    keys = ', '.join('t.' + k for k in keys.split(', '))
    return keys, f'select {keys}, sum(x) s, count(*) n, max(y) y from {rows} group by {keys}{having}'


def reader(keys, name):
    """One query over the CTE `g` and facts, with columns k and v."""
    f = R.choice('fh')
    key = R.choice([k[2:] for k in keys.split(', ') if k != 't.c'])
    mine = 'e' if key == 'a' and R.random() < .15 else key
    where = R.choice([f'w.m = {R.randrange(10)}', f'w.d < {R.randrange(1, 12)}', 'w.q = 1', f'w.m = {R.randrange(10)} and f.p > 40', 'w.m > 90', 'true'])
    base = R.choice([f'{f} f join w on f.d = w.d', f'{f} f join w on f.d = w.d', f'{f} f cross join w'])
    if 'cross' in base: where += ' and w.d = f.d'
    if R.random() < .15: base, where = f'{f} f', f'f.d = {R.randrange(100)}'
    on = f'f.{mine} = {name}.{key}'
    low = R.choice(['', '', f' and {name}.n > 18', f' and {name}.y > 990'])
    shape = R.randrange(7)
    if shape < 3: return f'select f.{mine}::varchar k, sum(f.p + {name}.s) v from {base} join g {name} on {on}{low} where {where} group by f.{mine}'
    if shape == 3: return f'select f.{mine}::varchar k, f.p + {name}.n v from {base} left join g {name} on {on}{low} where {where}'
    if shape == 4: return f'select f.{mine}::varchar k, f.p v from {base} where {where} and f.{mine} in (select {name}.{key} from g {name} where {name}.n > 2{low})'
    if shape == 5: return f'select f.{mine}::varchar k, count(*) v from {base} where {where} and not exists (select 1 from g {name} where {on}{low}) group by f.{mine}'
    return f'select {name}.{key}::varchar k, max({name}.s) v from {base} cross join g {name} cross join h h2 where {where} and {on} and h2.{key} = {name}.{key} and h2.p > 80{low} group by {name}.{key}'


def query():
    keys, g = cte()
    some = [reader(keys, f'g{i}') for i in range(R.choice([2, 2, 2, 3, 4]))]
    q = R.choice([' union all '.join(some), ' union all '.join(some), f'select x0.k, x0.v, x1.v v1 from ({some[0]}) x0 full join ({some[1]}) x1 on x0.k = x1.k', f'select * from ({" union all ".join(some)}) u order by k, v limit 9'])
    if R.random() < .1: q += f' union all select {keys.split(", ")[0][2:]}::varchar, s from g' if 'v1' not in q and 'limit' not in q else ''
    return f'with g as materialized ({g}) {q}'


def files(q):
    return re.sub(r'\b(from|join) ([tfhw])\b(?: (f|h2)\b)?', lambda m: f"{m[1]} '{T}/{m[2]}.parquet' {m[3] or m[2]}", q)


show = lambda v: format(float(v), '.9g') if isinstance(v, (int, float)) or hasattr(v, 'as_tuple') else v
count = lambda rows: collections.Counter(tuple(map(show, x)) for x in rows)
bad, shared, skipped = 0, 0, 0
try:
    for i in range(N):
        q = files(query() + ' ')
        try: want = C.execute(q).fetchall()
        except duckdb.Error: skipped += 1; continue
        shared += 'after the joins' in subprocess.run([BIN, '--folder', T + '/none', '--stats', q], capture_output=True, text=True).stderr
        for more in [], ['--without', 'split-unions']:
            out = f'{T}/out.parquet'
            r = subprocess.run([BIN, '--folder', T + '/none', *more, f"copy ({q}) to '{out}' (format parquet)"], capture_output=True, text=True, timeout=120)
            got = C.execute(f"select * from '{out}'").fetchall() if r.returncode == 0 else None
            if got is None or count(got) != count(want):
                bad += 1
                print('DIFFERENT', more, r.stderr[-300:] if got is None else (len(got), len(want)), '\n', q)
            if os.path.exists(out): os.remove(out)
finally:
    shutil.rmtree(T)
print(f'{N} queries, {shared} with joins before the grouping, {skipped} refused by DuckDB, {bad} bad')
sys.exit(bad > 0)
