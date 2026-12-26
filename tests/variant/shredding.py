"""COPY with SHREDDING against DuckDB 2.0.1.

shredding.py BINARY SEED N. Each round writes random variants, split by a random type that some of them fit, and reads the file back:
iceblood has to give the texts that it had before, and so does DuckDB, which also has to find the same columns as in a file of its own.
"""
import csv, io, os, random, subprocess, sys, tempfile

import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
CON = duckdb.connect()
CON.execute("SET TimeZone = 'UTC'")
R = random.Random(SEED)
D = tempfile.mkdtemp(prefix='iceblood-shredding-')
VALUES = {
    'BOOLEAN': ['true', 'false'], 'TINYINT': ['1', '-128', '127'], 'SMALLINT': ['300', '-32768'], 'INTEGER': ['70000', '-2147483648', '5'],
    'BIGINT': ['9223372036854775807', '-5000000000', '0'], 'DOUBLE': ['1.5', '-1e300', '0.1'], 'FLOAT': ['2.5', '-0.75'],
    'DECIMAL(4,1)': ['12.5', '-999.9'], 'DECIMAL(9,2)': ['1.25', '9999999.99'], 'DECIMAL(18,3)': ['123456789012.345'], 'DECIMAL(38,4)': ['1234567890123456789012345.6789', '-0.0001'],
    'DATE': ["'2024-02-29'", "'1969-12-31'"], 'TIME': ["'10:11:12.5'"], 'TIMESTAMP': ["'2024-01-02 03:04:05.678'", "'1900-01-01'"],
    'TIMESTAMPTZ': ["'2024-01-02 03:04:05+00'"], 'TIMESTAMP_NS': ["'2024-01-02 03:04:05.123456789'"], 'VARCHAR': ["''", "'text'", "'ünï'", "'42'"],
    'BLOB': ["'\\x00\\xFF'"], 'UUID': ["'47183823-2574-4bfd-b411-99ed177d3e43'"],
}


def ours(sql):
    p = os.path.join(D, 'q.sql')
    open(p, 'w').write(sql)
    r = subprocess.run([BIN, '--file', p], capture_output=True, text=True, cwd=D, timeout=60)
    if r.returncode: sys.exit(f'seed {SEED}: iceblood failed: {(r.stderr or r.stdout)[:500]}\n{sql}')
    return [tuple(x) for x in csv.reader(io.StringIO(r.stdout.split('time_us=')[0]))][1:]


def duck(sql): return [tuple('' if x is None else str(x) for x in row) for row in CON.execute(sql).fetchall()]


def some_type(depth):
    k = R.random()
    if depth < 3 and k < 0.3: return {n: some_type(depth + 1) for n in R.sample(['b', 'a', 'Z', 'long name', 'é'], R.randint(1, 4))}
    if depth < 3 and k < 0.45: return [some_type(depth + 1)]
    return 'VARIANT' if k > 0.97 else R.choice(list(VALUES))


def named(t):
    if isinstance(t, dict): return 'STRUCT(' + ', '.join(f'"{n}" {named(x)}' for n, x in t.items()) + ')'
    return named(t[0]) + '[]' if isinstance(t, list) else t


def value(t, depth=0):
    """An expression for a value that fits `t`, or not quite."""
    k = R.random()
    if k < 0.08: return 'NULL::VARIANT'
    if k < 0.2: t = some_type(depth)
    if t == 'VARIANT': t = 'INTEGER[]' if R.random() < 0.3 else 'BIGINT'
    if t == 'INTEGER[]': return '[1, NULL, 3]::VARIANT'
    if isinstance(t, dict):
        kids = [(n, x) for n, x in t.items() if R.random() < 0.85] + ([('more', 'INTEGER')] if R.random() < 0.2 else [])
        if not kids: kids = [('other', 'VARCHAR')]
        return '{' + ', '.join(f"'{n}': {value(x, depth + 1)}" for n, x in kids) + '}::VARIANT'
    if isinstance(t, list):
        return '[' + ', '.join(value(t[0], depth + 1) for _ in range(R.randint(1, 4))) + ']::VARIANT'
    v = R.choice(VALUES[t])
    return f'({v})::{t}::VARIANT'


bad = 0
for i in range(N):
    t = some_type(0)
    rows = [value(t) for _ in range(R.randint(1, 12))]
    table = 'SELECT * FROM (' + ' UNION ALL '.join(f'SELECT {k} AS id, {v} AS v' for k, v in enumerate(rows)) + ') t'
    option = "SHREDDING {v: '" + named(t) + "'}"
    size = R.choice(['', ', ROW_GROUP_SIZE 2'])
    show = 'SELECT id, v::VARCHAR FROM {} ORDER BY id;'
    mine, theirs = os.path.join(D, f'{i}.parquet'), os.path.join(D, f'{i}d.parquet')
    ours(f"COPY ({table}) TO '{mine}' ({option}{size});")
    duck(f"COPY ({table}) TO '{theirs}' ({option});")
    columns = "SELECT path_in_schema, type FROM parquet_metadata('{}') GROUP BY ALL ORDER BY ALL;"
    checks = [('iceblood reads its own', ours(show.format(f"({table})")), ours(show.format(f"'{mine}'"))),
              ('DuckDB reads iceblood', duck(show.format(f"({table})")), duck(show.format(f"'{mine}'"))),
              ('iceblood reads DuckDB', ours(show.format(f"({table})")), ours(show.format(f"'{theirs}'"))),
              ('columns', duck(columns.format(theirs)), duck(columns.format(mine)))]
    for what, a, b in checks:
        if a != b:
            bad += 1
            print(f'seed {SEED} round {i}, {what}: {option}{size}\n  {table}\n  {a}\n  {b}')
print(f'{N} files, {bad} differences')
sys.exit(bad > 0)
