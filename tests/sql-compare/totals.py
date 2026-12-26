# totals.py BIN SEED N: random SUM, AVG and COUNT without GROUP BY over whole numbers, decimals and floats against DuckDB, for the sums that
# the scan makes from dictionary codes (pkg/parquet/totals.blood), and distinct counts, minima and groupings that take each number of a
# dictionary once (pkg/parquet/met.blood). Files with long and short runs, nulls, extreme values, unsigned types,
# plain and delta pages, and an Iceberg table with deleted rows, an added column and one that became wider. Each query also runs without
# the shortcut. Needs duckdb and pyarrow.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb, pyarrow.parquet as pq

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-totals-'); D = duckdb.connect()
os.mkdir(T + '/none'); os.mkdir(T + '/lake')
TYPES = {'TINYINT': 7, 'SMALLINT': 15, 'INTEGER': 31, 'BIGINT': 63, 'UTINYINT': 8, 'USMALLINT': 16, 'UINTEGER': 32, 'UBIGINT': 64, 'DECIMAL(9,2)': 29, 'DECIMAL(18,3)': 59, 'DECIMAL(30,4)': 90, 'DOUBLE': 40, 'DATE': 14}
SUMMED = [t for t in TYPES if t != 'DATE']


def column(kind):
    bits, m = TYPES[kind], R.randrange(1, 9999, 2)
    values = C([1, 2, 30, 700, 40000])
    code = C([f'(i * {m}) % {values}', f'(i // {C([5, 90, 5000])}) % {values}', f'least(i * {m} % 77, i * 31 % {values})'])
    if kind == 'DATE': v = f"DATE '2026-01-01' + ({code})::INT"
    elif kind == 'DOUBLE': v = f'({code}) / 8'
    else:
        most = 2 ** bits - 1
        step = C([1, max(1, most // values)])
        if kind[:7] == 'DECIMAL': v = f"(({code}) * {min(step, 10 ** int(kind[8:].split(',')[0]) // 10 ** int(kind[:-1].split(',')[1]) // values or 1)})"
        else: v = f'(({code}) * {step}::HUGEINT % {most})'
        if kind[0] != 'U' and C([0, 1]): v = f'CASE WHEN i % 3 = 1 THEN -{v} ELSE {v} END'
    v = f'({v})::{kind}'
    return f'CASE WHEN {C([f"i % {C([2, 13, 9000])} = 0", f"i // 3000 % 3 = 1", "true"])} THEN NULL ELSE {v} END' if R.random() < .4 else v


tables = []
for k in range(8):
    kinds = [C(list(TYPES)) for _ in range(5)]
    cols = ', '.join(f'{column(t)} c{j}' for j, t in enumerate(kinds))
    os.mkdir(f'{T}/t{k}')
    for f in range(C([1, 3])):
        n, group = C([0, 1, 900, 60000, 200000]), C([2048, 50000, 122880])
        rows = D.sql(f"SELECT {cols} FROM range({f * 7}, {f * 7 + n}) t(i)")
        path = f'{T}/t{k}/{f}.parquet'
        if C([0, 1]): D.execute(f"COPY (SELECT {cols} FROM range({f * 7}, {f * 7 + n}) t(i)) TO '{path}' (ROW_GROUP_SIZE {group}, PARQUET_VERSION {C(['V1', 'V2'])}{C(['', ', DICTIONARY_SIZE_LIMIT 1'])})")
        else: pq.write_table(rows.to_arrow_table(), path, row_group_size=group, use_dictionary=C([True, True, False]), data_page_size=C([1000, 1 << 20]), data_page_version=C(['1.0', '2.0']), dictionary_pagesize_limit=C([2000, 1 << 20]), compression=C(['snappy', 'zstd', 'none']))
    tables.append((f"'{T}/t{k}/*.parquet'", f"'{T}/t{k}/*.parquet'", kinds))


def ice(q, *more):
    return subprocess.run([BIN, '--folder', T + '/lake', *more, q], capture_output=True, text=True, timeout=120)


# The Iceberg table and its twin in DuckDB.
kinds = ['INTEGER', 'BIGINT', 'DECIMAL(9,2)', 'BIGINT', 'INTEGER']
steps = ['CREATE TABLE u (c0 INTEGER, c1 BIGINT, c2 DECIMAL(9,2), c4 INTEGER)']
rows = lambda a, b: f'SELECT (i % 9)::INTEGER, (i // 400 % 50)::BIGINT * 1000000007, (i % 30)::DECIMAL(9,2) / 4, i::INTEGER FROM range({a}, {b}) t(i)'
steps += [f'INSERT INTO u {rows(0, 50000)}', f'INSERT INTO u {rows(50000, 90000)}', f'DELETE FROM u WHERE c4 % {C([97, 7])} = 3 AND c4 < 50000', 'ALTER TABLE u ADD COLUMN c3 BIGINT', 'ALTER TABLE u ALTER COLUMN c0 TYPE BIGINT']
steps += [f'INSERT INTO u (c0, c1, c2, c4, c3) SELECT c0, c1, c2, c4, i % 5 FROM (SELECT (i % 9)::BIGINT * 5000000000, i, (i % 3)::DECIMAL(9,2), i::INTEGER, i FROM range(90000, 130000) t(i)) x(c0, c1, c2, c4, i)', 'DELETE FROM u WHERE c4 >= 129000']
for s in steps:
    D.execute(s)
    p = ice(s.replace(' u ', ' default.u ', 1))
    if p.returncode: sys.exit(f'{s}: {p.stderr}')
tables.append(('default.u', 'u', kinds))


def plain(v):
    # Which zero is the least depends on the order of the rows.
    if v == '-0': return '0'
    if v is None or v in ('', 'NULL'): return 'NULL'
    try: return '%.13g' % (float(v) + 0.0) if '.' in str(v) or 'e' in str(v) else str(int(v))
    except (TypeError, ValueError): return str(v)


def query(kinds):
    out = []
    for _ in range(C([1, 2, 5])):
        j = R.randrange(5)
        f = C(['count', 'sum', 'avg', 'sum']) if kinds[j] in SUMMED else 'count'
        out.append(C([f'{f}(c{j})'] * 6 + ['count(*)', f'{f}(DISTINCT c{j})', f'{f}(c{j}) FILTER (WHERE c0 IS NOT NULL)', f'min(c{j})', f'{f}(c{j} + 1)' if f != 'count' else 'count(*)']))
    where = C([''] * 8 + ['WHERE c1 IS NOT NULL', 'WHERE c0 <> c1' if 'DATE' not in kinds[:2] else ''])
    return f"SELECT {', '.join(out)} FROM {{}} {where}"


def once(kinds):
    # What repeated values don't change.
    j = R.randrange(5)
    c, whole = f'c{j}', kinds[j] in SUMMED and kinds[j] != 'DOUBLE'
    aggs = [f'count(DISTINCT {c})', f'min({c})', f'max({c})'] + [f'{f}(DISTINCT {c})' for f in ('sum', 'avg') if whole]
    if kinds[j] != 'DATE' and whole and kinds[j][:3] != 'DEC': aggs += [f'bit_and({c})', f'bit_or({c})']
    some = ', '.join(R.sample(aggs, C([1, 1, 2, 3])))
    extra = C([''] * 4 + [', count(*)', f', count({c})'])
    return C([f'SELECT {some}{extra} FROM {{}}'] * 3 + [f'SELECT DISTINCT {c} FROM {{}}', f'SELECT {c}{extra} FROM {{}} GROUP BY {c}', f'SELECT {c}, {some}{extra} FROM {{}} GROUP BY {c}', f'SELECT {c}, {some} FROM {{}} GROUP BY ROLLUP ({c})', f'SELECT count(*), count({c}) FROM (SELECT DISTINCT {c} FROM {{}}) y'])


bad = 0
for _ in range(N):
    ours, theirs, kinds = C(tables[-1:] * 2 + tables)
    q = once(kinds) if R.random() < .5 else query(kinds)
    if R.random() < .2: q = f'{q} UNION ALL {q}' if R.random() < .5 else q.replace('{}', '(SELECT * FROM {} UNION ALL SELECT * FROM {}) x')
    want = sorted(tuple(plain(v) for v in r) for r in D.execute(q.replace('{}', theirs)).fetchall())
    for more in [], ['--without', 'totals'], ['--workers', '1']:
        p = ice(q.replace('{}', ours), *more)
        got = sorted(tuple(plain(v) for v in r) for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if r and not r[0].startswith('time_us='))
        if p.returncode or got != want: bad += 1; print('BAD', more, q.replace('{}', ours), kinds, got[:3], want[:3], p.stderr[-300:], flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
