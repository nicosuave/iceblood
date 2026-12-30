# code_runs.py BIN SEED N: random filtered and grouped count/sum/avg queries over dictionary-encoded,
# mixed-encoding, plain, nullable, extreme-value, text, and Iceberg (with position/equality deletes and
# schema evolution) tables against DuckDB 2.0.1 and `--without totals`. Needs duckdb and pyarrow.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb, pyarrow as pa, pyarrow.parquet as pq

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-code-runs-'); D = duckdb.connect()
os.mkdir(T + '/lake')
NUM_TYPES = {
    'TINYINT': 7, 'SMALLINT': 15, 'INTEGER': 31, 'BIGINT': 63,
    'UTINYINT': 8, 'USMALLINT': 16, 'UINTEGER': 32, 'UBIGINT': 64,
    'DECIMAL(9,2)': 29, 'DECIMAL(18,3)': 59, 'DECIMAL(30,4)': 90,
    'DOUBLE': 40, 'DATE': 14,
}
ALL_TYPES = list(NUM_TYPES) + ['VARCHAR']
SUMMED = [t for t in NUM_TYPES if t != 'DATE']


def col_expr(kind):
    if kind == 'VARCHAR':
        values = C([1, 2, 12, 80, 900])
        code = C([f'(i // {C([1, 7, 150])}) % {values}', f'(i * {R.randrange(1, 997, 2)}) % {values}'])
        v = f"CASE WHEN ({code}) = 0 THEN '' ELSE 'val_' || ({code})::VARCHAR END"
        return f"CASE WHEN i % {C([3, 17, 1009])} = 0 THEN NULL ELSE {v} END" if R.random() < .45 else v
    bits, m = NUM_TYPES[kind], R.randrange(1, 9999, 2)
    values = C([1, 2, 11, 63, 700, 5000])
    code = C([f'(i // {C([1, 13, 400])}) % {values}', f'(i * {m}) % {values}', f'CASE WHEN i % {C([5, 40])} = 0 THEN (i * 7) % {values} ELSE 0 END'])
    if kind == 'DATE':
        v = f"DATE '2024-01-01' + ({code})::INT"
    elif kind == 'DOUBLE':
        v = f"CASE WHEN i % 11 = 0 THEN -0.0 ELSE ({code}) / 8.0 END"
    else:
        most = 2 ** bits - 1
        step = C([1, max(1, most // max(values, 1))])
        if kind[:7] == 'DECIMAL':
            p, s = map(int, kind[8:-1].split(','))
            cap = max(1, (10 ** (p - s) - 1) // max(values, 1))
            v = f"(({code}) * {min(step, cap)})"
        else:
            v = f"(({code}) * {step}::HUGEINT % {most})"
        if kind[0] != 'U' and C([0, 1]):
            v = f"CASE WHEN i % 3 = 1 THEN -{v} ELSE {v} END"
    v = f"({v})::{kind}"
    if R.random() < .45:
        v = f"CASE WHEN {C([f'i % {C([2, 11, 1000])} = 0', 'i // 500 % 3 = 1', 'true'])} THEN NULL ELSE {v} END"
    return v


tables = []
# 1. Multi-file Parquet tables with mixed encodings, V1/V2, dictionary fallback mid-chunk, and all-null groups.
for k in range(6):
    kinds = [C(ALL_TYPES) for _ in range(4)]
    cols = ', '.join(f'{col_expr(t)} c{j}' for j, t in enumerate(kinds))
    os.mkdir(f'{T}/t{k}')
    for f in range(C([1, 2, 3])):
        n = C([0, 1, 700, 25000, 80000])
        group = C([4096, 20000, 65536])
        path = f'{T}/t{k}/{f}.parquet'
        rows = D.sql(f"SELECT {cols} FROM range({f * 19}, {f * 19 + n}) t(i)")
        if C([0, 1]):
            D.execute(f"COPY (SELECT {cols} FROM range({f * 19}, {f * 19 + n}) t(i)) TO '{path}' (ROW_GROUP_SIZE {group}, PARQUET_VERSION {C(['V1', 'V2'])}{C(['', ', DICTIONARY_SIZE_LIMIT 1'])})")
        else:
            pq.write_table(
                rows.to_arrow_table(), path, row_group_size=group,
                use_dictionary=C([True, True, False]),
                data_page_size=C([1024, 16384, 1 << 20]),
                data_page_version=C(['1.0', '2.0']),
                dictionary_pagesize_limit=C([256, 2048, 1 << 20]),
                compression=C(['snappy', 'zstd', 'none']),
            )
    tables.append((f"'{T}/t{k}/*.parquet'", f"'{T}/t{k}/*.parquet'", kinds))

# 2. Parquet file with unused dictionary entries (via PyArrow DictionaryArray) and duplicate dictionary values.
os.mkdir(f'{T}/unused')
dict_vals = pa.array([0, 5, 10, 5, 99, 100, -7, 42], type=pa.int32())  # duplicate 5, unused 99, 100, -7, 42
idxs = pa.array([0, 0, 1, 2, 3, None, 0, 1, 2, 3] * 1200, type=pa.int32())
str_dict = pa.array(['', 'alpha', 'beta', 'alpha', 'unused_1', 'unused_2'], type=pa.string())
str_idxs = pa.array([0, 1, 2, 3, None, 0, 1, 0, 2, 3] * 1200, type=pa.int32())
unused_tbl = pa.table({'c0': pa.DictionaryArray.from_arrays(idxs, dict_vals), 'c1': pa.DictionaryArray.from_arrays(str_idxs, str_dict)})
pq.write_table(unused_tbl, f'{T}/unused/0.parquet', use_dictionary=True, row_group_size=6000)
tables.append((f"'{T}/unused/*.parquet'", f"'{T}/unused/*.parquet'", ['INTEGER', 'VARCHAR']))


def ice(q, *more):
    return subprocess.run([BIN, '--folder', T + '/lake', *more, q], capture_output=True, text=True, timeout=120)


# 3. Iceberg table with position deletes, equality deletes, added column, and type widening.
ice_kinds = ['INTEGER', 'BIGINT', 'VARCHAR', 'BIGINT', 'INTEGER']
steps = [
    'CREATE TABLE u (c0 INTEGER, c1 BIGINT, c2 VARCHAR, c4 INTEGER)',
    "INSERT INTO u SELECT (CASE WHEN i % 7 = 0 THEN NULL ELSE (i // 100 % 11) END)::INTEGER, (i // 200 % 19)::BIGINT * 1000000007, CASE WHEN i % 5 = 0 THEN '' ELSE 'k_' || (i // 50 % 23)::VARCHAR END, i::INTEGER FROM range(0, 40000) t(i)",
    "INSERT INTO u SELECT (i // 150 % 13)::INTEGER, (i // 300 % 7)::BIGINT, CASE WHEN i % 9 = 0 THEN NULL ELSE 'k_' || (i // 80 % 17)::VARCHAR END, i::INTEGER FROM range(40000, 75000) t(i)",
    'DELETE FROM u WHERE c4 % 19 = 3 AND c4 < 40000',
    'ALTER TABLE u ADD COLUMN c3 BIGINT',
    'ALTER TABLE u ALTER COLUMN c0 TYPE BIGINT',
    "INSERT INTO u (c0, c1, c2, c4, c3) SELECT (i // 100 % 9)::BIGINT * 5000000000, i::BIGINT % 31, 'w_' || (i % 13)::VARCHAR, i::INTEGER, (i % 5)::BIGINT FROM range(75000, 105000) t(i)",
    'DELETE FROM u WHERE c4 >= 104000',
]
for s in steps:
    D.execute(s)
    p = ice(s.replace(' u ', ' default.u ', 1))
    if p.returncode:
        sys.exit(f'{s}: {p.stderr}')
tables.append(('default.u', 'u', ice_kinds))


def plain(v):
    if v == '-0': return '0'
    if v is None or v in ('', 'NULL'): return 'NULL'
    try:
        return '%.13g' % (float(v) + 0.0) if '.' in str(v) or 'e' in str(v) else str(int(v))
    except (TypeError, ValueError):
        return str(v)


def predicate(j, kind):
    c = f'c{j}'
    if kind == 'VARCHAR':
        return C(['', f"WHERE {c} <> ''", f"WHERE {c} = 'val_1'", f"WHERE {c} IN ('val_1', 'val_2', 'alpha', 'k_1')", f"WHERE {c} > 'a'"])
    if kind == 'DATE':
        return C(['', f"WHERE {c} <> DATE '2024-01-01'", f"WHERE {c} >= DATE '2024-01-05'", f"WHERE {c} IN (DATE '2024-01-01', DATE '2024-01-03')"])
    if kind == 'DOUBLE':
        return C(['', f"WHERE {c} <> 0.0", f"WHERE {c} > 1.0"])
    if kind[:7] == 'DECIMAL':
        return C(['', f"WHERE {c} <> 0", f"WHERE {c} > 0", f"WHERE {c} BETWEEN -50 AND 50"])
    v = C([0, 1, 5, 10])
    return C(['', f'WHERE {c} <> {v}', f'WHERE {c} > {v}', f'WHERE {c} <= {v}', f'WHERE {c} BETWEEN 0 AND 100', f'WHERE {c} IN (0, 1, 5, 10)', f'WHERE {c} IS NOT NULL'])


def make_query(kinds):
    j = R.randrange(len(kinds))
    kind = kinds[j]
    c = f'c{j}'
    can_sum = kind in SUMMED
    where = predicate(j, kind)
    mode = C(['ungrouped', 'grouped', 'grouped', 'grouped_top'])
    if mode == 'ungrouped':
        if not where:
            where = predicate(j, kind)
        aggs = ['count(*)', f'count({c})'] + ([f'sum({c})', f'avg({c})'] if can_sum else [])
        pick = ', '.join(R.sample(aggs, R.randint(1, len(aggs))))
        return f'SELECT {pick} FROM {{}} {where}'
    aggs = ['count(*)', f'count({c})'] + ([f'sum({c})', f'avg({c})'] if can_sum else [])
    pick = ', '.join(R.sample(aggs, R.randint(1, len(aggs))))
    if mode == 'grouped':
        if R.random() < 0.2:
            return f'SELECT {c} FROM {{}} {where} GROUP BY {c}'
        having = C(['', 'HAVING count(*) > 5'])
        return f'SELECT {c}, {pick} FROM {{}} {where} GROUP BY {c} {having}'
    return f'SELECT {c}, count(*) AS n FROM {{}} {where} GROUP BY {c} ORDER BY n DESC, {c} ASC LIMIT 10'


bad = 0
for idx in range(N):
    ours, theirs, kinds = C(tables[-2:] * 2 + tables)
    q = make_query(kinds)
    want = sorted(tuple(plain(v) for v in r) for r in D.execute(q.replace('{}', theirs)).fetchall())
    runs = [[], ['--without', 'totals'], ['--workers', '1']]
    if idx % 10 == 0:
        runs.append(['--memory', '2'])
    for more in runs:
        p = ice(q.replace('{}', ours), *more)
        got = sorted(tuple(plain(v) for v in r or ['']) for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (r and r[0].startswith('time_us=')))
        if p.returncode or got != want:
            bad += 1
            print('BAD', more, q.replace('{}', ours), kinds, got[:3], want[:3], p.stderr[-300:], flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
