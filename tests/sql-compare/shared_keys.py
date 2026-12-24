# shared_keys.py BIN SEED N: random joins that read one grouping (a CTE, or equal correlated subqueries) two or three times by
# different keys, checked against DuckDB with and without `--without split-unions`. For pkg/engine/united_keys.blood. Ends by
# checking how many groups such queries make. Needs duckdb.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-shared-')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
gap = lambda e: f"case when random() < .06 then null else {e} end"
# `far` has values too far apart for a bitmap, `t` is text, `p` a decimal of the same scale on both sides.
for name, n, span in ('o', 2000, 6000), ('b', 30000, 6000), ('c', 3000, 6000):
    C.execute(f"""create table {name} as select i id, k, j, k * 10000000019 far, 'n' || k t, 'n' || j u, (k / 4)::decimal(9, 2) p, date '2020-01-01' + k::int d, (i % 97)::int x
        from (select i, {gap('(random() * %d)::bigint - 300' % span)} k, {gap('(random() * %d)::bigint' % span)} j from range({n}) r(i)) order by k""")
    C.execute(f"copy {name} to '{T}/{name}.parquet' (row_group_size 2048)")

PAIRS = {'k': ['k', 'j', 'k + 7', 'j - 1', 'x'], 'far': ['far', 'j * 10000000019', 'far + 10000000019'], 't': ['t', 'u', "t || ''", "'n' || x"], 'p': ['p', '(p + 3)::decimal(9, 2)'], 'd': ['d', 'd + 2', "date '2020-01-01' + x"]}


def few():
    return R.choice(['id = %d' % R.randrange(2000), 'id < %d' % R.randrange(60), 'x = 3', "t = 'n%d'" % R.randrange(6000), 'x > 500', 'x < 50', 'true'])


def body():
    """A grouping by one or two keys, and the names of those."""
    keys = R.sample(sorted(PAIRS), R.choice([1, 1, 1, 2]))
    aggs = R.choice(['count(*) n, max(id) m', 'sum(k) n, min(x) m', 'count(distinct x) n, max(u) m'])
    src = R.choice(['b', 'b', 'b where x < 60', '(select b.* from b join c on b.x = c.x and c.id < 97) b'])
    return keys, f"select {', '.join(f'{k} g_{k}' for k in keys)}, {aggs} from {src} group by {', '.join(keys)}" + R.choice(['', '', '', ' having count(*) > 4'])


def query():
    keys, g = body()
    on = lambda z: ' and '.join(f"o.{e} = {z}.g_{k}" if re.fullmatch(r'\w+', e) else f"{re.sub(R_COL, lambda m: 'o.' + m[0], e)} = {z}.g_{k}" for k in keys for e in [R.choice(PAIRS[k])]) + R.choice(['', '', '', f' and {z}.n > 2'])
    n = R.choice([2, 2, 2, 3])
    said, joins, wheres = ['count(*)', 'sum(o.id)'], [], []
    for i in range(n):
        z, kind = f'z{i}', R.choice(['left join'] * 6 + ['join', 'join', 'exists', 'not exists', 'value', 'value', 'full join', 'right join'])
        if kind == 'exists' or kind == 'not exists': wheres.append(f'{kind} (select 1 from g {z} where {on(z)})')
        elif kind == 'value': said.append(f'count((select max(n) from g {z} where {on(z)}))')
        else:
            joins.append(f'{kind} g {z} on {on(z)}')
            said += [f'sum({z}.n)', f'max({z}.m)']
            if R.random() < .1: wheres.append(f'{z}.n is not null')
    outer = f"(select * from o where {few()}) o"
    if R.random() < .2: outer += ' join c on c.k = o.j'
    q = f"select {', '.join(said)} from {outer} {' '.join(joins)}" + (f" where {' and '.join(wheres)}" if wheres else '')
    if R.random() < .1: q += ' union all select ' + ', '.join(f'{s}' for s in ['(select count(*) from g)'] + ['null'] * (len(said) - 1))
    # Without the CTE, equal groupings are found by the planner.
    if R.random() < .4: return re.sub(r'\bg (z\d)', lambda m: f'({g}) {m[1]}', q).replace('from g)', f'from ({g}) z)')
    return f"with g as {R.choice(['', '', 'materialized '])}({g}) {q}"


R_COL = r"\b(?:id|k|j|far|t|u|p|d|x)\b(?!')"


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


files = lambda q: re.sub(r'\b(from|join) ([obc])\b(?! on|\.)( b\b)?', lambda m: f"{m[1]} '{T}/{m[2]}.parquet' {m[2]}", q).replace('join c on', f"join '{T}/c.parquet' c on")
os.mkdir(T + '/none')


def ice(q, *more):
    return subprocess.run([BIN, '--folder', T + '/none', *more, files(q)], capture_output=True, text=True, timeout=120)


bad = refused = pruned = 0
for i in range(N):
    q = query()
    try: want = sorted([plain(v) for v in x] for x in C.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; continue
    for more in ['--stats'], ['--without', 'split-unions']:
        r = ice(q, *more)
        pruned += 'only the rows that its readers need' in r.stdout + r.stderr
        got = 'failed: ' + r.stderr[:300] if r.returncode else sorted([plain(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout.split('time_us')[0])))[1:] if x)
        if got != want: bad += 1; print('BAD', more, files(q), '\n  got ', str(got)[:300], '\n  want', str(want)[:300], flush=True)
g = '(select k g, count(*) n from b group by 1)'
for name, q in [('two left joins', f'select o.id, y.n, z.n from o left join {g} y on y.g = o.k left join {g} z on z.g = o.j where o.id < 20'),
                ('a CTE', f'with g as {g} select o.id, y.n, z.n from o left join g y on y.g = o.k left join g z on z.g = o.j where o.id < 20'),
                ('two subqueries', 'select o.id, (select count(*) from b where b.k = o.k), (select count(*) from b where b.k = o.j) from o where o.id < 20'),
                ('EXISTS and a left join', f'with g as {g} select o.id, y.n from o left join g y on y.g = o.k where o.id < 20 and exists (select 1 from g z where z.g = o.j and z.n > 1)'),
                ('EXISTS', f'select o.id from o where o.id < 20 and exists (select 1 from {g} z where z.g = o.j and z.n > 1)')]:
    said = ice('explain analyze ' + q).stdout
    groups = [int(x.replace(',', '')) for x in re.findall(r'into groups by .*? ([\d,]+) +[\d.]+ m?s$', said, re.M)]
    if len(groups) != 1 or groups[0] > 40: bad += 1; print('BAD groups', name, groups)
print(f'{seed}: {N} queries, {refused} refused by DuckDB, {pruned} pruned, {bad} bad')
