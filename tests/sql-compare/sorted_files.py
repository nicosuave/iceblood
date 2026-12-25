# sorted_files.py BIN SEED N: random `ORDER BY` and `LIMIT` over sorted files, against DuckDB. For pkg/engine/sort_elim.blood and
# pkg/scan/limit_order.blood. The files are sorted by one or two keys of every type, in both directions, with NULLs, NaN, -0.0, long and
# non-ASCII texts, equal values across files and row groups, a second key that is only nearly sorted, and at times a declared order that
# the rows don't have. The same rows are read as plain files and as an Iceberg table with an order and, at times, deleted rows. Fails too
# when hardly any query leaves out the sort. Needs duckdb, pyarrow and pyiceberg.
import csv, io, json, os, random, re, subprocess, sys, tempfile
import duckdb, pyarrow as pa, pyarrow.parquet as pq

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
csv.field_size_limit(1 << 30)
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-sorted-')
os.mkdir(T + '/none')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
C.execute("set timezone = 'UTC'")
KEYS = {
    'i': '(random() * {d})::int - {d} // 2', 'b': '(random() * {d})::bigint * 1000003', 'dt': "date '1969-12-01' + (random() * {d})::int",
    'ts': "timestamp '1969-12-31 23:00' + interval ((random() * {d})::int) second", 'tz': "timestamptz '2020-01-01 00:00+00' + interval ((random() * {d})::int) minute",
    'dc': '((random() - .5) * {d})::decimal(12, 2)', 'f': "case (random() * 60)::int when 1 then '-0.0'::double when 2 then 0.0 else ((random() - .5) * {d})::int / 8.0 end",
    'fn': "case (random() * 60)::int when 1 then 'nan'::double when 2 then 'inf'::double when 3 then '-inf'::double else ((random() - .5) * {d})::int / 8.0 end",
    's': "'k' || (random() * {d})::int", 'sl': "repeat('same long start ', 8) || (random() * {d})::int", 'su': "chr(200 + (random() * 70)::int) || chr(65 + (random() * 40)::int) || (random() * {d})::int",
    'o': 'random() < .5',
}
TYPES = {'i': 'int', 'b': 'long', 'dt': 'date', 'ts': 'timestamp', 'tz': 'timestamptz', 'dc': 'decimal(12, 2)', 'f': 'double', 'fn': 'double', 's': 'string', 'sl': 'string', 'su': 'string', 'o': 'boolean'}


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v): return '%.9g' % (float(v) + 0.0)
    return v.lower() if v in ('True', 'False') else re.sub(r'(\+00(:00)?|\.0+)$', '', v)


def run(*words):
    p = subprocess.run([BIN, '--stats', *words], capture_output=True, text=True, timeout=120)
    return p, [tuple(plain(v) for v in x) for x in list(csv.reader(io.StringIO(p.stdout.split('time_us')[0])))[1:] if x]


def made(n, k1, k2, desc, first, desc2, first2, lie):
    """`n`: files of table `t{n}`, sorted by k1, k2. Returns the paths."""
    rows, d, nulls = R.choice([300, 3000, 12000]), R.choice([3, 40, 3000, 10**6]), R.choice([0, 0, .03, .4])
    some = lambda e: f'case when random() < {nulls} then null else {e} end'
    second = '' if k2 is None else f', {some(KEYS[k2].format(d=R.choice([5, 1000])))} b'
    C.execute(f'create or replace table t{n} as select {some(KEYS[k1].format(d=d))} a{second}, i v, i % 7 w, \'p\' || (i % 50) p, case when i % 5000 = 9 then 123456789012345678901234567.89 else (random() - .5) * 1000 end::decimal(30, 2) x from range({rows}) x(i)')
    by = f"a {'desc' if desc else 'asc'} nulls {'first' if first else 'last'}" + ('' if k2 is None else f", b {'desc' if desc2 else 'asc'} nulls {'first' if first2 else 'last'}")
    all_rows = C.execute(f'select * from t{n} order by {by}, v').to_arrow_table()
    count = R.choice([1, 1, 2, 5])
    cuts = [0] + sorted(R.sample(range(1, rows), count - 1)) + [rows]
    files = []
    os.makedirs(f'{T}/t{n}')
    for f in range(count):
        part = all_rows.slice(cuts[f], cuts[f + 1] - cuts[f])
        if lie and f == count - 1: part = part.take(pa.array(R.sample(range(len(part)), len(part)))) if R.random() < .5 else part.take(pa.array(list(range(len(part)))[1:] + [0]))
        path = f'{T}/t{n}/{R.randrange(10**6):06}_{f}.parquet'
        order = [pq.SortingColumn(0, desc, first)] + ([] if k2 is None else [pq.SortingColumn(1, desc2, first2)])
        pq.write_table(part, path, row_group_size=R.choice([100, 1000, 5000, 10**6]), sorting_columns=order, write_page_index=R.random() < .7, data_page_size=R.choice([512, 4096, 1 << 20]), write_batch_size=64, use_dictionary=R.random() < .6)
        files.append(path)
    return files


def iceberg(n, k1, k2, desc, first, desc2, first2, files):
    """The same files as an Iceberg table that iceblood wrote, sorted by its order, with some rows deleted."""
    order = f"a {'desc' if desc else 'asc'} nulls {'first' if first else 'last'}" + ('' if k2 is None else f", b {'desc' if desc2 else 'asc'} nulls {'first' if first2 else 'last'}")
    cols = f'a {TYPES[k1]}' + ('' if k2 is None else f', b {TYPES[k2]}') + ', v bigint, w bigint, p string, x decimal(30, 2)'
    lists = ', '.join(f"'{f}'" for f in files)
    said = [f'create table m.t{n} ({cols})', f'alter table m.t{n} write ordered by {order}', f'insert into m.t{n} select * from read_parquet([{lists}])', f"call system.rewrite_data_files(table => 'm.t{n}', strategy => 'sort', options => map('rewrite-all', 'true', 'target-file-size-bytes', '{R.choice([20000, 60000, 10**8])}'))"]
    if R.random() < .6: said.append(f'delete from m.t{n} where v % {R.choice([3, 10, 97])} = 1')
    for s in said:
        p = subprocess.run([BIN, '--folder', T + '/lake', s], capture_output=True, text=True)
        if p.returncode: raise SystemExit(f'{s}\n{p.stdout}{p.stderr}')
    if len(said) > 4: C.execute(f'delete from t{n} where {said[4].split("where ")[1]}')


WHERE = ['w = 3', 'v < 200', 'v >= 100', "p like '%1%'", 'a is not null', 'a is null', 'w < 5', 'v % 2 = 0', "p in ('p1', 'p2', 'p30')", 'w >= 0', 'v >= 0 and w <= 6']
NEAR = ['a >= {}', 'a < {}', 'a <> {}', 'a > {}']
bad = left = 0
os.makedirs(T + '/lake/m')
for i in range(N):
    n = i // 12
    if i % 12 == 0:
        k1, k2 = R.choice(list(KEYS)), R.choice([None, None] + list(KEYS))
        desc, first, desc2, first2, lie = R.random() < .4, R.random() < .5, R.random() < .4, R.random() < .5, R.random() < .2
        files = made(n, k1, k2, desc, first, desc2, first2, lie)
        lake = R.random() < .6
        if lake: iceberg(n, k1, k2, desc, first, desc2, first2, files)
    flip = R.random() < .4
    way = lambda d, f: f"{'desc' if d != flip else 'asc'} nulls {'first' if f != flip else 'last'}"
    if R.random() < .15: way = lambda d, f: R.choice(['', 'desc', 'asc nulls first', 'desc nulls last'])
    by = [f'a {way(desc, first)}'] + ([] if k2 is None or R.random() < .4 else [f'b {way(desc2, first2)}'])
    where = [w for w in WHERE if R.random() < .1]
    if where == [] and R.random() < .3:
        x = C.execute(f'select a from t{n} where a is not null order by random() limit 1').fetchone()
        if x and k1 not in ('o', 'fn', 'f', 'tz'):
            cast = {'i': 'int', 'b': 'bigint', 'dt': 'date', 'ts': 'timestamp', 'dc': 'decimal(12, 2)'}.get(k1, 'varchar')
            where = [w.format(f"'{x[0]}'::{cast}") for w in R.sample(NEAR, R.choice([1, 1, 2]))]
    cond = f" where {' and '.join(where)}" if where else ''
    keys = ['a'] + (['b'] if len(by) > 1 else [])
    limit = R.choice(['', f' limit {R.choice([1, 7, 100, 1000, 20000])}', f' limit {R.choice([5, 300])} offset {R.choice([1, 90, 2500])}'])
    source = f'm.t{n}' if lake else f"read_parquet([{', '.join(repr(f) for f in R.sample(files, len(files)))}])"
    words = ('--workers', str(R.choice([1, 2, 4])), '--folder', T + ('/lake' if lake else '/none'))
    if limit and R.random() < .3:
        # Any rows will do, as long as they are different ones of the right number that pass.
        q = f'select v from {source}{cond}{limit}'
        p, got = run(*words, q)
        all_v = {plain(x[0]) for x in C.execute(f'select v from t{n}{cond}').fetchall()}
        want = C.execute(f'select count(*) from (select v from t{n}{cond}{limit})').fetchone()[0]
        fine = len(got) == want and len(set(got)) == want and all(x[0] in all_v for x in got)
    else:
        q = f"select {', '.join(keys)}, x, v from {source}{cond} order by {', '.join(by)}{limit}"
        p, got = run(*words, q)
        mine = q.replace(source, f't{n}', 1)
        want = [tuple(plain(v) for v in x) for x in C.execute(re.sub(r"'(tz)'", '', mine)).fetchall()]
        # Rows with equal keys may come in any order, but must be rows of the table, each once.
        ks = [x[:-2] for x in got]
        rows = {plain(x[-1]): tuple(plain(v) for v in x[:-1]) for x in C.execute(f"select {', '.join(keys)}, x, v from t{n}{cond}").fetchall()}
        fine = ks == [x[:-2] for x in want] and len({x[-1] for x in got}) == len(got) and all(rows.get(x[-1]) == x[:-1] for x in got)
    left += 'sort-elim' in p.stdout + p.stderr
    if p.returncode or not fine:
        bad += 1
        print('BAD', words, k1, k2, desc, first, desc2, first2, 'lie' if lie else '', q, p.stderr[-300:] if p.returncode else f'{len(got)} rows', sep='\n  ')
print(f'{N} queries, {bad} bad, {left} without a sort; files in {T}')
sys.exit(bad > 0 or left < N // 20)
