# groups_fused.py BIN SEED N: random groupings of one table or join by the same keys with different filters, joined to each other or
# to a table on those keys (inner, left, or as correlated subqueries), with HAVING, computed columns, empty sides, null keys and
# distinct and filtered aggregates. Checked against DuckDB with and without `--without fuse`. For pkg/engine/groups_fused.blood.
# Needs duckdb.
import collections, os, random, shutil, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-groups-')
C = duckdb.connect()
C.execute(f"""copy (select i id, case when i % 13 > 0 then i * 7 % 400 end a, 'g' || i * 7 % 60 b, i % 11 c, case when i % 17 > 0 then (i * 7 % 400)::varchar end s, (i * 31 % 1000)::decimal(9, 2) / 4 x,
    case when i % 5 > 0 then i * 17 % 301 end y, (i % 64) / 8.0::double e, date '2025-01-01' + (i // 200)::int d, timestamp '2025-01-01' + interval (i * 7) minute t from range(20000) r(i)) to '{T}/t.parquet' (row_group_size 4096)""")
C.execute(f"copy (select case when i % 50 > 0 then i end a, 'g' || i % 70 b, i % 4 r, i::varchar s, date '2025-01-01' + (i % 90)::int d from range(450) r(i)) to '{T}/p.parquet'")
C.execute(f"copy (select i k, i % 4 r, 'n' || i % 3 n from range(9) r(i)) to '{T}/u.parquet'")
os.mkdir(T + '/none')
FILTERS = ['c = 3', 'c < 5', 'c >= 8', "b = 'g7'", "b in ('g1', 'g2', 'g3')", "d < date '2025-03-01'", "d >= date '2025-03-20'", "d between date '2025-02-01' and date '2025-02-03'",
           "t >= timestamp '2025-03-10'", 'y is null', 'y > 100', 'id < 0', 'c = 3 or y < 20', "b like 'g1%'", 'x > e', 'a > 100', 'a < 20', "t::date = date '2025-01-09'"]


def agg():
    v = R.choice(['y', 'x', 'e', 'x * y', 'id', 'c', 'd', 't', 'b'])
    a = R.choice(['count({})', 'count(*)', 'count(*)', 'min({})', 'max({})', 'count(distinct {})', 'sum({})', 'avg({})']) if v not in 'dtb' else R.choice(['count({})', 'min({})', 'max({})', 'count(distinct {})'])
    if R.random() < .1: a = R.choice(['max(case when c = 4 then 1 else 0 end)', 'arg_max(id, id)', "coalesce(max(y), -1)", 'count(distinct d) > 3', 'sum(y) / count(y)', 'sum(100 // c)' if R.random() < .3 else 'bool_or(c = 2)'])
    return a.format(v) + (f' filter (c > {R.randrange(4)})' if R.random() < .1 and 'filter' not in a and a[-1] == ')' and a[:3] in ('cou', 'min', 'max', 'avg') else '')


def side(key, source, i, shared):
    where = shared + R.sample(FILTERS, R.choice([0, 1, 1, 1, 2]))
    aggs = [agg() for _ in range(R.choice([1, 1, 2, 3]))]
    keys = key.split(', ')
    k = [f'{x} k{j}' for j, x in enumerate(keys)]
    if R.random() < .3: k.reverse()
    q = f"select {', '.join(k)}, {', '.join(f'{a} v{j}' for j, a in enumerate(aggs))} from {source}" + (f" where {' and '.join(where)}" if where else '') + f' group by {", ".join(keys)}'
    if R.random() < .15: q += R.choice([' having count(*) > 2', f' having min(id) < {R.randrange(500)}', ' having max(y) > 290'])
    return q, len(aggs), where


def query():
    source = R.choice(['t', 't', 't', 't', 't join u on t.c = u.k', "t join u on t.c = u.k and u.r < 2", '(select *, a + 0 z from t where c <> 1) t'])
    key = R.choice(['a', 'a', 'b', 'a, b', 's', 't.d', 'a % 50', 's::int', 'd, b'])
    n = R.choice([2, 2, 2, 3, 3, 4])
    shared = R.sample(FILTERS, 1) if R.random() < .3 else []
    if R.random() < .2 and key in ('a', 'b', 's::int'):
        subs = []
        for i in range(n):
            where = shared + R.sample(FILTERS, R.choice([0, 1, 1]))
            subs.append(f"(select {agg()} from {source} where {' and '.join(where + ['t.' + key + ' = p.' + ('a' if key != 'b' else 'b')])}) w{i}")
        return f"select p.*, {', '.join(subs)} from p" + R.choice([' where p.r = 1', ' where p.a in (3, 9, 77)', '', ' where p.a < 0'])
    parts = [side(key, source, i, shared) for i in range(n)]
    m = len(key.split(', '))
    on = lambda a, b: ' and '.join(f'{a}.k{j} = {b}.k{j}' for j in range(m))
    simple = {'a': 'a', 'b': 'b', 's': 's', 't.d': 'd', 's::int': 'a', 'd, b': 'd, b', 'a, b': 'a, b', 'a % 50': 'a'}[key].split(', ')
    base = R.random() < .5
    where = R.choice(['', '', '', ' where g0.v0 is not null', ' where g1.v0 is null', ' where g0.v0 > 5' if parts[0][0].split(' v0')[0].endswith('count(*)') else ''])
    shown = ', '.join(R.choice([f'g{i}.*', f'coalesce(g{i}.v0::varchar, \'none\'), g{i}.k0', f'g{i}.v0']) for i in range(n))
    froms = f'p ' if base else f'({parts[0][0]}) g0 '
    for i in range(0 if base else 1, n):
        join = R.choice(['join', 'left join', 'left join', 'left join'])
        other = R.randrange(0, i) if i and R.random() < .2 else None
        cond = on(f'g{other or 0}', f'g{i}') if other is not None or not base else ' and '.join(f'p.{x} = g{i}.k{j}' for j, x in enumerate(simple))
        froms += f'{join} ({parts[i][0]}) g{i} on {cond} '
    q = f'select {shown}{", p.a, p.r" if base else ""} from {froms}{where}'
    if R.random() < .2: q = f'select count(*), {", ".join(f"count(q.w{i})" for i in range(n))} from (select {", ".join(f"g{i}.v0 w{i}" for i in range(n))} from {froms}{where}) q'
    return q


def files(q):
    for t in 'tup': q = q.replace(f'from {t} ', f"from '{T}/{t}.parquet' {t} ").replace(f'from {t})', f"from '{T}/{t}.parquet' {t})").replace(f'join {t} ', f"join '{T}/{t}.parquet' {t} ")
    return q


show = lambda v: format(float(v), '.9g') if isinstance(v, (int, float)) or hasattr(v, 'as_tuple') else v
count = lambda rows: collections.Counter(tuple(map(show, x)) for x in rows)
bad, fused, skipped = 0, 0, 0
try:
    for i in range(N):
        q = files(query() + ' ')
        try: want = C.execute(q).fetchall()
        except duckdb.Error: skipped += 1; continue
        for more in [], ['--without', 'fuse']:
            out = f'{T}/out.parquet'
            r = subprocess.run([BIN, '--folder', T + '/none', '--stats', *more, f"copy ({q}) to '{out}' (format parquet)"], capture_output=True, text=True, timeout=120)
            got = C.execute(f"select * from '{out}'").fetchall() if r.returncode == 0 else None
            fused += 'one scan for' in r.stdout + r.stderr
            if got is None or count(got) != count(want):
                bad += 1
                print('DIFFERENT', more, r.stderr[-300:] if got is None else (len(got), len(want)), '\n', q)
            if os.path.exists(out): os.remove(out)
finally:
    shutil.rmtree(T)
print(f'{N} queries, {fused} with groupings fused, {skipped} refused by DuckDB, {bad} bad')
sys.exit(bad > 0)
