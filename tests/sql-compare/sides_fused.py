# sides_fused.py BIN SEED N: random UNIONs of filters and projections over the same tables, CTEs and nested unions, checked against
# DuckDB with and without `--without fuse`. For pkg/engine/sides_fused.blood. Ends by counting the scans of some. Needs duckdb.
import csv, io, os, random, re, shutil, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-sides-')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
gap = lambda e: f'case when random() < .1 then null else {e} end'
for t in 'tu':
    C.execute(f"create table {t} as select i a, {gap('(random() * 40)::int')} b, {gap('(random() * 9)::int')} c, {gap('chr(97 + (random() * 6)::int)')} s from range(3000) r(i)")
    C.execute(f"copy {t} to '{T}/{t}.parquet' (row_group_size 2048)")


def cond():
    n = R.randrange(1, 9)
    return R.choice([f'a % {n} = 0', f'b % {n} = 1', f'b + c > {n * 4}', f'a < {n * 300}', f'b = {n}', f'b between {n} and {n * 3}', f"s = '{R.choice('abcdef')}'", f"s || c = 'a{n}'", 'c is null', 's is not null',
                     f'not (b % {n} = 1)', f'(b = {n} or c = {n})', f"length(s) = {R.randrange(1, 3)}", f'b in ({n}, {n + 3})', f'coalesce(c, 0) * 2 < {n}', 'false', 'true', f'c < (select max(c) - {n} from u)'])


where = lambda: R.choice(['', ' where ' + ' and '.join(cond() for _ in range(R.choice([1, 1, 2, 3])))])


def side(cols, src, depth):
    """A query with the output columns `cols` over `src`."""
    k = R.random()
    if k < .12 and depth: return '(' + union(cols, src, depth - 1) + ')'
    if k < .2: return f'select {R.choice([cols, "a, b, c", "b, c, a % 3", "c, b, a"]) if cols.count(",") == 2 else cols} from {src}{where()}'
    if k < .32: return f'select {cols} from (select * from {src}{where()}) x{where()}'
    if k < .4: return f'select {cols} from {R.choice("tu")}{where()}'
    if k < .45: return f'select {cols} from {src}{where()} limit 100000'
    return f'select {cols} from {src}{where()}'


def union(cols, src, depth=1):
    out = side(cols, src, depth)
    for _ in range(R.choice([1, 1, 1, 2, 3])): out += f" {R.choice(['union', 'union', 'union', 'union all', 'except'])} {side(cols, src, depth)}"
    return out


def query():
    cols = R.choice(['a, b, c', 'b, c', 'b', 's', 'c, s', 'b + 1, c', 'a % 5, b * 2, c', 'b, b', "upper(s), c"])
    src = R.choice(['t', 't', 'q'])
    head = f"with q as (select a, b, c, s from t{where()}) " if src == 'q' else ''
    n = cols.count(',') + 1
    q = union(cols, src)
    names = ', '.join(f'x{i}' for i in range(n))
    return head + R.choice([q, f'select count(*), min(x0), max(x0) from ({q}) z({names})', f'select distinct x0 from ({q}) z({names})', f'select x0, count(*) from ({q}) z({names}) group by 1',
                            f'select count(*) from u where b::varchar in (select x0::varchar from ({q}) z({names}))'])


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?', v) else v


files = lambda q: re.sub(r'\bfrom ([tu])\b', lambda m: f"from '{T}/{m[1]}.parquet'", q)
os.mkdir(T + '/none')


def ice(q, *more):
    return subprocess.run([BIN, '--folder', T + '/none', *more, files(q)], capture_output=True, text=True, timeout=60)


bad = refused = 0
for i in range(N):
    q = query()
    try: want = sorted([plain(v) for v in x] for x in C.execute(q).fetchall())
    except duckdb.Error: refused += 1; continue
    for more in [], ['--without', 'fuse']:
        r = ice(q, *more)
        got = 'failed: ' + r.stderr[:300] if r.returncode else sorted([plain(v) for v in x] for x in list(csv.reader(io.StringIO('\n'.join(l for l in r.stdout.split('\n') if not l.startswith('time_us')))))[1:] if x)
        if got != want: bad += 1; print('BAD', more, q, '\n  got ', str(got)[:300], '\n  want', str(want)[:300], flush=True)
for scans, q in [(1, 'select b, c from t where a % 3 = 0 union select b, c from t where a % 5 = 0'),
                 (1, 'with q as (select * from t where b < 20) select * from q where a % 3 = 0 union select * from q where a % 5 = 0 union select * from q where c + 1 = 3'),
                 (1, 'select b from t where b = 3 union select b from t where b = 9'),
                 (1, 'select b from t where b = 3 union select b from t'),
                 (2, 'select b, c from t where a = 3 union select b, c from t where b = 5'),  # Each may skip by its own column.
                 (2, 'select b, c from t where a % 3 = 0 union all select b, c from t where a % 5 = 0'),
                 (2, 'select b, c from t where a % 3 = 0 union select c, b from t where a % 5 = 0')]:
    r = ice('explain ' + q)
    if len(re.findall(r'^ *scan ', r.stdout, re.M)) != scans: bad += 1; print('BAD scans, not', scans, q, r.stdout + r.stderr)
print(f'{seed}: {N} queries, {refused} refused by DuckDB, {bad} bad')
shutil.rmtree(T)
sys.exit(bad > 0)
