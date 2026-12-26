# computed_keys.py BIN SEED N: random joins and correlated subqueries whose keys one side computes (casts to text and back,
# arithmetic, dates), over outer sides that are large, small or empty, checked against DuckDB with and without
# `--without keys`. For pkg/engine/computed_keys.blood. Ends by checking how many rows such queries read. Needs duckdb.
import csv, io, os, random, re, shutil, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-computed-')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
gap = lambda e: f"case when random() < .08 then null else {e} end"
for name, n, span in ('o', 3000, 9000), ('b', 20000, 9000), ('c', 9000, 9000):
    C.execute(f"""create table {name} as select i id, k, d, p, t, w, x, m from (select i, {gap('(random() * %d)::bigint - 300' % span)} k from range({n}) r(i)),
        lateral (select date '2026-01-01' + (k % 400)::int d, (k / 4)::decimal(9, 2) p, {gap('k::varchar')} t,
        case (i % 5)::int when 0 then '0' || k when 1 then ' ' || k when 2 then 'x' when 3 then (date '2026-01-01' + (k % 400)::int)::varchar else k::varchar end w, (i % 97)::int x, {gap("timestamp '2026-01-01' + to_minutes(k * 50 + i % 7)")} m) order by k""")
    C.execute(f"copy {name} to '{T}/{name}.parquet' (row_group_size 2048)")


def key(a, b):
    """An equality between a column or expression of `a` and one of `b`."""
    n = R.randrange(1, 9)
    e = R.choice([('m::date', 'm::date'), ('d', 'm::date'), ('m::date', 'd'), ('x::double', 'x::double'), ('t', 'k::varchar'), ('w', 'k::varchar'), ('k::varchar', 'k::varchar'), ('k', f'k + {n}'), ('k', f'k // {n}'), ('k', 't::bigint'), ('t::bigint', 'k'), ('t::bigint', 't::bigint'), ('try_cast(w as bigint)', 'k'), (f'k // {n}', 'k'), ('k', f'k::int'), ('k::varchar', 't'), ('k::varchar', 'w'),
                  ('d', f'd + {n}'), ('d::varchar', 'd::varchar'), ('d::varchar', 'w'), ('w', 'd::varchar'), ('p', f'(p + {n})::decimal(9, 2)'), ('t', "coalesce(t, '7')"), ('t', "lower(w)"), ('k', 'coalesce(k, 5)'), ('k', 'k'), ('p::varchar', 'p::varchar'), ('t', "k || ''")])
    l, r = e if R.random() < .7 else e[::-1]
    at = lambda s, x: re.sub(r'\b([kdptwxm])\b(?!\()', s + r'.\1', x)
    return f'{at(b, l)} = {at(a, r)}' + ('' if R.random() < .8 else f' and {b}.x < {R.randrange(97)}')


def few(a):
    return R.choice([f'{a}.id = {R.randrange(3000)}', f'{a}.id < {R.randrange(40)}', f"{a}.t = '{R.randrange(9000)}'", f'{a}.x = 3', f'{a}.x > 500', f'{a}.k between 100 and {R.randrange(90, 200)}', 'true'])


def query():
    k = R.randrange(9)
    agg = lambda s: R.choice([f'count(*)', f'max({s}.id)', f'sum({s}.k)', f'count({s}.t)', f'coalesce(min({s}.x), -1)'])
    sub = lambda s, z: f'(select {agg(z)} from {s} {z} where {key("o", z)})'
    if k < 3: return f"select o.id, {', '.join(sub(R.choice('bc'), 'z' + str(i)) for i in range(R.choice([1, 1, 2, 3])))} from o where {few('o')}"
    if k == 3: return f"select count(*), sum(o.id), sum(z.id) from o join b z on {key('o', 'z')} where {few('o')}"
    if k == 4: return f"select o.id, count(z.id), sum(z.x) from o left join b z on {key('o', 'z')} where {few('o')} group by 1"
    if k == 5: return f"select count(*), sum(o.id) from o where {R.choice(['', 'not '])}exists (select 1 from b z where {key('o', 'z')}) and {few('o')}"
    if k == 6: return f"select count(*), sum(z.id) from b z where {R.choice(['k', 'k + 1', 't::bigint'])} {R.choice(['', 'not '])}in (select {R.choice(['k', 'k - 1', 't::bigint'])} from o where {few('o')})"
    if k == 7: return f"select count(*), sum(o.id), sum(z.id), sum(y.x) from o join c y on {key('o', 'y')} left join (select t, k, d, p, w, x, m, count(*) id from b group by all) z on {key('o', 'z')} where {few('o')}"
    return f"select count(*), sum(o.id), sum(z.id) from o full join b z on {key('o', 'z')} and {few('o')}"


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


files = lambda q: re.sub(r'\b(from|join) ([obc])\b( [zy]\d*)?', lambda m: f"{m[1]} '{T}/{m[2]}.parquet'{m[3] or ' ' + m[2]}", q)
os.mkdir(T + '/none')


def ice(q, *more):
    return subprocess.run([BIN, '--folder', T + '/none', *more, files(q)], capture_output=True, text=True, timeout=60)


bad = refused = empty = 0
for i in range(N):
    q = query()
    try: want = sorted([plain(v) for v in x] for x in C.execute(q).fetchall())
    # Whether an error in a condition is met depends on the order in which rows are asked.
    except duckdb.Error: refused += 1; continue
    empty += not want
    for more in [], ['--without', 'keys']:
        r = ice(q, *more)
        got = 'failed: ' + r.stderr[:300] if r.returncode else sorted([plain(v) for v in x] for x in list(csv.reader(io.StringIO('\n'.join(l for l in r.stdout.split('\n') if not l.startswith('time_us')))))[1:] if x)
        if got != want: bad += 1; print('BAD', more, q, '\n  got ', str(got)[:300], '\n  want', str(want)[:300], flush=True)
# Texts are only listed for scans of over a million rows.
C.execute(f"copy (select i id, i // 10 k, (i // 10)::varchar t from range(1500000) r(i)) to '{T}/big.parquet' (row_group_size 50000)")
sub = lambda on: f"(select count(*) from '{T}/big.parquet' z where {on})"
for name, q, most in [('text = cast', f'select {sub("z.t = o.k::varchar")} from o where o.id = 7', 50000),
                      ('cast = cast', f'select {sub("z.k::varchar = o.k::varchar")} from o where o.id = 7', 50000),
                      ('sum', f'select {sub("z.k = o.k + 3")} from o where o.id = 7', 50000),
                      ('two', f'select {sub("z.k = o.k")}, {sub("z.t = o.k::varchar").replace("count(*)", "max(id)")} from o where o.id = 7', 50000),
                      ('no rows', f"select {sub('z.t = o.k::varchar')} from o where o.t = 'none'", 0),
                      ('no rows, two', f"select {sub('z.k = o.k')}, {sub('z.k::varchar = o.t')} from o where o.t = 'none'", 0)]:
    r = ice(q, '--stats')
    # The one that spans two row groups may need both.
    read = [int(x) for x in re.findall(r'scan \S*/big\.parquet: (\d+) rows read', r.stdout + r.stderr)]
    if r.returncode or any(n > 2 * most for n in read) or not read and most: bad += 1; print('BAD reads', name, read, 'rows, not', most, r.stderr[:200] if r.returncode else '')
# No page of texts can be ruled out for a number, but the other column is only read where one is met.
r = ice(f'select {sub("z.t::bigint = o.k").replace("count(*)", "max(id)")} from o where o.id = 7', '--stats')
said = r.stdout + r.stderr
pages = re.search(r'big\.parquet: ScanStats .*?pages: (\d+)', said)
if '1500000 rows read, 10 kept' not in said or not pages or int(pages[1]) > 40: bad += 1; print('BAD late reads', said[:600])
print(f'{seed}: {N} queries, {refused} refused by DuckDB, {empty} without rows, {bad} bad')
shutil.rmtree(T)
sys.exit(bad > 0)
