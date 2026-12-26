"""edge_keys.py ICEBLOOD SEED N: joins, IN, NOT IN and EXISTS whose keys are far from 0, against DuckDB, on Iceberg tables and Parquet files: BIGINT near both of its ends and around 2^53 to 2^62, IDs made of a time and a counter,
TIMESTAMP, TIMESTAMP_NS and DATE near their ends, HUGEINT, UBIGINT and DECIMAL past 64 bits. The side that is built has 1 to 70,000 keys that fill their range, leave out one, are every other one or are spread, so scans are
filtered by a range, by its ends and a bitmap, or by blocks. Neighbours of such keys are often the same number as doubles."""
import os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb
BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); C = R.choice
T = tempfile.TemporaryDirectory(prefix='iceblood-edge-keys-'); LAKE = f'{T.name}/lake'; os.mkdir(LAKE); db = duckdb.connect(); db.execute("set timezone = 'UTC'")
ROWS, LAST = 40000, 2 ** 63 - 1
TYPES = {'bigint': ([LAST - ROWS, -LAST, -2 ** 62, 2 ** 62, 2 ** 57 - 500, 2 ** 53 - 500, -2 ** 53, 0, 4 * 10 ** 17], '{}::bigint'),
         'snowflake': ([1700000000000 << 22, 1766000000000 << 22, 1 << 61], '{}::bigint'),
         'timestamp': ([-10 ** 15, 1766 * 10 ** 12, 9223372036854775807 - 10 ** 16, -62 * 10 ** 15], 'make_timestamp({}::bigint)'),
         'nanos': ([LAST - 10 ** 12, -LAST + 10 ** 12, 1766 * 10 ** 15], 'make_timestamp_ns({}::bigint)'),
         'date': ([0, 20000, 2 * 10 ** 6, -700000], "(date '1970-01-01' + ({})::int)"),
         'decimal': ([10 ** 38 - 10 ** 6, -10 ** 38 + 10 ** 5, 2 ** 63 - 300, 2 ** 64 - 300, -2 ** 63 - 300, 4 * 10 ** 17], '{}::decimal(38,0)'),
         'small': ([10 ** 18 - 10 ** 6, -10 ** 18 + 10 ** 5, 4 * 10 ** 17, 0], '({}::decimal(18,0) / 100::int)::decimal(18,2)'),
         'huge': ([2 ** 126, -2 ** 126, 2 ** 63 - 300, -2 ** 63 - 300, 2 ** 64 - 300], '{}::hugeint')}
def run(sql, *how): return subprocess.run([BIN, '--no-init', '--folder', LAKE, *how, sql], capture_output=True, text=True, timeout=60)
sources = []
for name, (at, make) in TYPES.items():
    # A stretch of numbers at each of the places, some with gaps, in order or not. Nulls and repeats are among them.
    parts = [f"select {a}::hugeint + i * {C([1, 1, 2, 7])} n, i from range({C([300, 3000, ROWS // len(at)])}) r(i)" for a in at]
    file = f'{T.name}/{name}.parquet'; order = C(['n', 'hash(i)', 'i, n'])
    if name == 'huge': make, kept = 'n::varchar', 'k::hugeint'
    else: make, kept = make.format('n'), 'k'
    db.execute(f"copy (select {make} k, (hash(n) % 1000)::int v from ({' union all '.join(parts)}) order by {order}) to '{file}' (row_group_size {C([2048, 10000])})")
    table = name; p = run(f"create table {name} as select {kept} k, v from '{file}'")
    if p.returncode: sys.exit(p.stderr)
    sources.append((name, at, f"(select {kept} k, v from '{file}')", [f"(select {kept} k, v from '{file}')", name]))
def keys(name, at, wide):
    """The query for the built side: some of the places, a number of keys there, how far apart, and whether they are written out or computed."""
    make = TYPES[name][1]; few = R.random() < .6; places = R.sample(at, R.randint(1, min(3, len(at)))) if R.random() < .4 else [C(at)]
    if few:
        n = R.randint(1, 12); step = C([1, 1, 1, 2, 5]); start = R.choice([0, 1, 5, 290]); ks = [a + start + i * step for a in places for i in range(n)]
        if len(ks) > 2 and R.random() < .5: ks.pop(R.randrange(1, len(ks) - 1))
        R.shuffle(ks); ks += ks[:C([0, 0, 1])]
        rows = ', '.join('(' + make.format(f"('{k}'::hugeint)") + f', {i})' for i, k in enumerate(ks))
        return f'(select b, w from (values {rows}) v(b, w))'
    n, step = C([100, 2000, 70000]), C([1, 1, 2, 3]); n = min(n, 5000) if name == 'small' else n
    gone = C(['', '', f' where i <> {R.randrange(1, n - 1)}', ' where hash(i) % 3 > 0'])
    top = {'bigint': LAST, 'nanos': LAST}.get(name); limit = f" {'and' if gone else 'where'} '{places[0]}'::hugeint + i * {step} <= {top}" if top else ''
    return f"(select {make.format(f'({chr(39)}{places[0]}{chr(39)}::hugeint + i * {step})')} b, i::int w from range({n}) r(i){gone}{limit})"
def query():
    name, at, theirs, ours = C(sources); b = keys(name, at, ROWS); own = C(ours); neg = C(['not ', '', '', ''])
    q = C([f'select count(*) n, sum(v) s, min(k)::varchar lo, max(k)::varchar hi from $T t where k {neg}in (select b from {b})',
           f'select count(*) n, sum(v) s, sum(w) w, min(k)::varchar lo, max(b)::varchar hi from $T t join {b} b on k = b',
           f'select count(*) n, sum(v) s from $T t where {neg}exists (select 1 from {b} x where b = k{C(["", " and w < v"])})',
           f'select count(*) n, count(b) m, sum(w) w from $T t {C(["left", "right", "full"])} join {b} b on k = b',
           f'select k::varchar k, count(*) n, sum(w) w from $T t join {b} b on k = b group by all order by 1 limit 50',
           f'select count(*) n, sum(v) s from $T t join {b} b on k = b where v < 500 and w % 2 = 0',
           f'select count(*) n, sum(v) s from $T t join {b} b on k {C(["<", ">="])} b where w < 3',
           f'select count(*) n, sum(v) s from $T t where k = (select {C(["min", "max"])}(b) from {b})',
           f'select count(*) n from (select k from $T {C(["intersect", "except"])} select b from {b})'])
    return q.replace('$T', theirs), q.replace('$T', own), C([[], [], ['--workers', '1'], ['--workers', '4'], ['--memory', '20']])
def ours(k, q, how):
    out = f'{T.name}/out{k}.parquet'
    try: p = run(f"copy ({q}) to '{out}'", *how)
    except subprocess.TimeoutExpired: return 'no answer within 60 s'
    return p.stderr.strip()[-250:] if p.returncode else out
asked, refused, alone, bad = [query() for _ in range(N)], 0, 0, 0
with ThreadPoolExecutor(3) as pool:
    for k, ((theirs, q, how), got) in enumerate(zip(asked, pool.map(lambda a: ours(a[0], *a[1][1:]), enumerate(asked)))):
        fine, short = got.endswith('.parquet'), q.replace(T.name, 'T')
        try: db.execute(f'create or replace temp table w as {theirs}')
        except duckdb.Error as e:
            refused += 1
            if fine or R.random() < .02: print('DUCKDB REFUSES', short[:300], str(e)[:150])
            continue
        if not fine: alone += 1; print('ONLY US', how, short, '\n   ', got, flush=True); continue
        # DuckDB writes a sum of integers to Parquet as DOUBLE, ours as DECIMAL.
        diff = [db.execute(f'select columns(*)::varchar from (select * from {a} except all select * from {b}) order by all limit 2').fetchall() for a, b in (('w', f"'{got}'"), (f"'{got}'", 'w'))]
        if diff != [[], []]: bad += 1; print('BAD', how, short, 'DuckDB', diff[0], 'ours', diff[1], flush=True)
        os.remove(got)
print(f'{SEED}: {N} queries, {refused} refused by DuckDB, {alone} only by us, {bad} bad'); sys.exit(bad + alone > 0)
