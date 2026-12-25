# determined.py BIN SEED N: random GROUP BY, window and ORDER BY keys that are constant, equal to or determined by others (filters, joins to a unique
# side, projections, set operations, windows below), against DuckDB. NULLs, both zeros, NaN, sorted files of several row groups, decreasing and
# rounding expressions of the sort key, NULLS FIRST and LAST, empty inputs, LIMIT, and small memory limits. Sorted results are compared in order.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb, pyarrow.parquet as pq

BIN, R, N = os.path.abspath(sys.argv[1]), random.Random(int(sys.argv[2])), int(sys.argv[3])
C, T, db = R.choice, tempfile.mkdtemp(prefix='iceblood-determined-'), duckdb.connect()
db.execute("set timezone = 'UTC'")


def tables():
    n, d, order = C([0, 1, 500, 30000, 60000]), C([5, 400, 10 ** 6]), C(['k', 'k', 'ts', 'm', 'f'])
    desc, first = R.random() < .4, R.random() < .5
    db.execute(f"""create or replace table f as select case when hash(i) % {C([9, 50, 10 ** 12])} > 0 then (hash(i, 1) % {d})::bigint - {d} // 2 end k, i, (hash(i, 2) % 5)::int g, (hash(i, 3) % 60)::bigint fk,
        case hash(i, 4) % 9 when 0 then 0.0 when 1 then -0.0 when 2 then 'nan'::double when 3 then null else (hash(i, 4) % 7) / 4 end f, timestamp '2026-01-01' + interval (hash(i, 5) % {d}) minute ts,
        case when hash(i, 6) % 8 > 0 then (hash(i, 6) % {min(d, 10 ** 5)})::decimal(12, 4) / 32 end::decimal(12, 4) m, case when hash(i, 7) % 6 > 0 then 'T' || hash(i, 7) % 20 end s, 5 c from range({n}) r(i)""")
    groups = C([700, 9000, 10 ** 6])
    if n and R.random() < .4:
        # Each row group has one value, and later ones have lower `i`.
        order, desc, groups = C(['k', 'ts', 'm']), False, 700
        db.execute(f"create or replace table f as select * replace (({n} - 1 - i) // 700 as k, timestamp '2026-01-01' + interval (({n} - 1 - i) // 700 * 7) minute as ts, (({n} - 1 - i) // 700 / 32)::decimal(12, 4) as m) from f")
    db.execute(f"create or replace table d as select i::bigint pk, case when i % 7 > 0 then 'n' || i % 10 end name, (i % 4)::int cat, case i % 3 when 0 then 0.0 when 1 then -0.0 else 1.5 end z from range({C([0, 20, 60])}) r(i)")
    rows = db.sql(f"select * from f order by {order} {'desc' if desc else 'asc'} nulls {'first' if first else 'last'}, i").to_arrow_table()
    pq.write_table(rows, f'{T}/f.parquet', row_group_size=groups, sorting_columns=[pq.SortingColumn(rows.schema.names.index(order), desc, first), pq.SortingColumn(rows.schema.names.index('i'))])
    db.execute(f"copy d to '{T}/d.parquet'")
    return order, f" {'desc' if desc else 'asc'} nulls {'first' if first else 'last'}"


def source():
    f, d = f"'{T}/f.parquet' f", f"'{T}/d.parquet' d"
    where = C(['', '', ' where f.g = 2', ' where f.k = 3', ' where f.k is null', " where f.s = 'T3'", ' where f.f = 0', ' where f.f = 0.5', ' where f.k = f.fk', ' where f.k = f.fk and f.g = 1', ' where f.i < 0', ' where f.c = 5 and f.k is not null'])
    own = [('f.' + x, x) for x in ['k', 'i', 'g', 'fk', 'f', 'ts', 'm', 's', 'c']]
    how = R.random()
    if how < .4: return own, f'{f}{where}'
    dim = [('d.' + x, x) for x in ['pk', 'name', 'cat', 'z']]
    if how < .5: d = f"(select pk, any_value(name) name, max(cat) cat, min(abs(z)) z from {d} group by pk) d"
    if how < .55: d = f"(select z pk, count(*) cat, min(name) name, z from {d} group by z) d"
    on = 'f.f = d.pk' if .5 <= how < .55 else C(['f.fk = d.pk', 'f.fk = d.pk', 'f.fk = d.pk and f.g = d.cat', 'f.fk = d.pk and f.g > 1', 'f.fk = d.pk and d.cat = 1'])
    kind = C(['join', 'join', 'left join', 'right join', 'full join'])
    if how < .9: return own + dim, f'{f} {kind} {d} on {on}{where}'
    if how < .95: return own, f"(select * from {f} union all select * from {f}{where}) f"
    return own, f"(select * from (select *, row_number() over (partition by fk, g order by i) rn from {f}) where rn = 1) f"


MADE = {'k': ['-{}', '{} + 10', '7 - {}', '{} * -3', '{} // 10', '{}::decimal(20, 2)', '{} % 3', 'abs({})', '{}::varchar'], 'i': ['{} // 100', '-{}'], 'fk': ['{} + 1', '-{}'], 'f': ['{}::varchar', '1 / {}', '-{}', '{} + 1'],
        'ts': ["date_trunc('hour', {})", "date_trunc('day', {})", '{}::date', 'year({})', '{} + interval 1 hour', 'hour({})'], 'm': ['{}::decimal(12, 1)', '-{}', '{} * 2', 'floor({})', 'round({}, 1)', '{}::decimal(14, 6)', '{}::int', '{} / 3'],
        's': ['lower({})', "{} || 'x'", 'length({})'], 'g': ['{} * 2', '{}::varchar'], 'pk': ['{} + 1'], 'name': ['upper({})'], 'cat': ['-{}'], 'z': ['{}::varchar', '1 / {}'], 'c': ['{} + 1']}


def query(order, stored):
    cols, src = source()
    names = [n for _, n in cols]
    base = [f'{e} {n}' for e, n in cols]
    more = []
    for _ in range(C([0, 1, 2, 3])):
        n = C([order, order, C(names)])
        more.append((f'x{len(more)}', C(MADE[n]).format(dict((b, a) for a, b in cols)[n])))
    names += [n for n, _ in more]
    inner = f"(select {', '.join(base + [f'{e} {n}' for n, e in more])} from {src}) q"
    likely = lambda k: list(dict.fromkeys(C([order, C(names), C(names), *[n for n, _ in more]]) for _ in range(k)))
    way = lambda: C(['', '', ' desc']) + C(['', ' nulls first', ' nulls last'])
    what = R.random()
    if what < .25:
        # Values of several row groups tie once rounded, and the next key then decides among them.
        e = C(MADE[order] + ['{}']).format(order)
        return f"select {e} x, i from '{T}/f.parquet' order by x{C([stored, stored, way()])}, i{C(['', '', ' desc'])} limit {C([1, 10, 900])}", 2
    if what < .45:
        ks = likely(C([2, 3, 4, 5]))
        q = f"select {', '.join(ks)}, count(*) n, sum(i) si, max(s) ms from {inner} group by {', '.join(ks)}" + C(['', '', ' having count(*) > 2'])
        if R.random() < .3: q = q.replace('select ', 'select distinct ').split(', count(*)')[0] + f' from {inner}'
        return q, 0
    if what < .6:
        part, by = likely(C([1, 2, 3])), likely(C([1, 2, 3]))
        os_ = ', '.join(b + way() for b in by)
        fn = C(['rank()', 'dense_rank()', 'count(*)', 'sum(i)', 'max(k)', 'min(m)', 'percent_rank()'])
        q = f"select *, {fn} over (partition by {', '.join(part)} order by {os_}) w, count(*) over (partition by {', '.join(part)}) v, row_number() over (partition by {part[0]} order by {os_}, i) r from {inner}"
        if R.random() < .5: return f'select i, w, v, r from ({q})', 0
        outer = likely(C([1, 2]))
        return f"select {', '.join(outer)}, i, w, v from ({q}) order by {', '.join(o + way() for o in outer)}, i", len(outer) + 1
    ks = likely(C([1, 2, 3]))
    if R.random() < .3: inner = f"(select *, {C(['max(k)', 'min(m)', 'count(k)', 'row_number()', 'sum(i)'])} over (order by {order}{way()}, i {C(['', 'rows between current row and unbounded following'])}) w from {inner}) q"; ks = C([['w'], ks, ks + ['w'], ['w'] + ks])
    q = f"select {', '.join(ks)}, i from {inner} order by {', '.join(k + way() for k in ks)}"
    if R.random() < .4: return q + f', i limit {C([1, 10, 3000])} offset {C([0, 0, 7])}', len(ks) + 1
    return q, len(ks)


def plain(v):
    v = 'NULL' if v is None or v == '' else str(v)
    try: return '%.9g' % (float(v) + 0.0)
    except ValueError: return v.lower()


bad = failed = 0
for n in range(N):
    if n % 6 == 0: order, stored = tables()
    q, sorted_by = query(order, stored)
    # DuckDB 2.0.1 skips row groups by statistics that leave out NaN, and loses rows of `ORDER BY f DESC LIMIT n`: it reads tables.
    theirs = re.sub(r"'[^' ]*/([a-z]+)\.parquet'", r'\1', q)
    try: want = [tuple(map(plain, r)) for r in db.execute(f'select columns(*)::varchar from ({theirs}) z' if not sorted_by else theirs).fetchall()]
    except duckdb.Error as e: want = str(e)[:150]
    text = q if sorted_by else f'select columns(*)::varchar from ({q}) z'
    p = subprocess.run([BIN, '--no-init', '--mode', 'csv', '--workers', str(C([1, 3])), *C([[], [], ['--memory', '64']]), text], capture_output=True, text=True, timeout=200)
    if p.returncode or isinstance(want, str):
        failed += 1
        if (p.returncode == 0) != (not isinstance(want, str)): bad += 1; print('ONE FAILS', q, '|', p.stderr[:200], '|', str(want)[:150])
        continue
    got = [tuple(map(plain, r)) for r in csv.reader(io.StringIO(p.stdout))][1:]
    got = [r for r in got if not r[0].startswith('time_us=')]
    keys = lambda rows: [r[:sorted_by] for r in rows]
    if sorted(got) != sorted(want) or keys(got) != keys(want):
        bad += 1
        print('WRONG', q, '|', len(got), len(want), next(((a, b) for a, b in zip(got if sorted_by else sorted(got), want if sorted_by else sorted(want)) if a != b), None))
print(f'{sys.argv[2]}: {N} queries, {bad} bad, {failed} fail in both')
sys.exit(bad > 0)
