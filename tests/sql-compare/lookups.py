"""lookups.py ICEBLOOD SEED N: values looked up in lists and maps of another type than theirs, against DuckDB: `list_contains`, `list_position`, `list_has_any`, `list_has_all`, `IN`, `= ANY`,
map subscripts and `map_contains`, with constants and columns on either side, NULLs, fractions, values past the elements' range and times within days. Each query has 60 rows from Parquet."""
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb
BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); C = R.choice
T = tempfile.TemporaryDirectory(prefix='iceblood-lookups-'); db = duckdb.connect(); db.execute("set timezone='UTC'")
NUM = {'tinyint': ['0', '1', '2', '-1', '127'], 'integer': ['0', '1', '2', '3', '-1', '200', '2147483647'], 'bigint': ['0', '1', '2', '9007199254740993', '9223372036854775807'], 'ubigint': ['0', '1', '2', '18446744073709551615'],
       'hugeint': ['0', '1', '2', '170141183460469231731687303715884105727', '9007199254740993'], 'decimal(5,1)': ['0', '1.5', '2', '1', '-1'], 'decimal(18,3)': ['1.5', '1.504', '2', '0', '1'], 'decimal(30,2)': ['1.5', '2', '1', '1.25'],
       'float': ['1.5', '0.1', '1', '2', '16777217'], 'double': ['1.5', '0.1', '1', '2', '9007199254740992', '-0.0', "'nan'"]}
DAY = {'date': ["'2024-01-01'", "'2024-01-02'"], 'timestamp': ["'2024-01-01'", "'2024-01-01 10:30:00'", "'2024-01-02'"], 'timestamp_ns': ["'2024-01-01'", "'2024-01-01 10:30:00.000000005'"], 'timestamp_s': ["'2024-01-01'", "'2024-01-01 10:30:00'"], 'timestamptz': ["'2024-01-01'", "'2024-01-01 10:30:00+00'"]}
TEXT = {'varchar': ["'a'", "'B'", "''", "'1'"]}
def value(t, null=.1): return f'null::{t}' if R.random() < null else f'{C(ALL[t])}::{t}'
ALL = {**NUM, **DAY, **TEXT}
def items(t, null=.15): return f"[{', '.join(value(t, null) for _ in range(R.randrange(4)))}]::{t}[]"
def query(k):
    kind = C([NUM, NUM, NUM, DAY, TEXT]); a, b = C(list(kind)), C(list(kind)); rows = []
    for i in range(60):
        keys = list(dict.fromkeys(C(ALL[a]) for _ in range(3)))
        rows.append(f"({i}, {'null::' + a + '[]' if R.random() < .08 else items(a)}, {value(b)}, {items(b)}, map([{', '.join(f'{x}::{a}' for x in keys)}], [{', '.join(map(str, range(len(keys))))}]))")
    f = f'{T.name}/{k}.parquet'; db.execute(f"copy (select * from (values {', '.join(rows)}) v(i, l, x, r, m)) to '{f}' (row_group_size 2048)")
    l, x, r = C(['l', 'l', items(a)]), C(['x', 'x', value(b)]), C(['r', 'r', items(b)]); m = 'm'
    e = C([f'list_contains({l}, {x})', f'list_contains({l}, {x})', f'list_position({l}, {x})', f'list_has_any({l}, {r})', f'list_has_all({l}, {r})', f'{x} = any({l})', f'{x} in ({value(a)}, {value(a)})', f'{m}[{x}]', f'map_contains({m}, {x})',
           f'{x} in (l[1], l[2])', f'len(list_filter({l}, lambda e: e = {x}))', f'list_intersect({l}, {r}) = []', f'l[1] = {x}', f'{l} = {r}', f'map_extract({m}, {x})', f'list_contains(map_keys({m}), {x})'])
    return C([f"select i, ({e})::varchar v from '{f}'", f"select i, ({e})::varchar v from '{f}'", f"select i, null v from '{f}' where ({e})::varchar not in ('false', '0', '[]')"])
def ours(q):
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True, timeout=30)
    return p.stderr.strip()[:200] if p.returncode else sorted(list(csv.reader(io.StringIO(p.stdout)))[1:])
asked = []; both = theirs = alone = bad = 0
for k in range(N):
    q = query(k)
    try: asked.append((q, sorted([str(i), 'NULL' if v is None else str(v)] for i, v in db.execute(q).fetchall())))
    except duckdb.Error as e: asked.append((q, str(e)[:150]))
with ThreadPoolExecutor(3) as pool:
    for (q, want), got in zip(asked, pool.map(lambda a: ours(a[0]), asked)):
        if isinstance(want, str): both += isinstance(got, str); theirs += not isinstance(got, str)
        elif isinstance(got, str): alone += 1; print('ONLY US', duckdb.sql("select typeof(l), typeof(x) from '" + T.name + q.split(T.name)[1].split(chr(39))[0] + "' limit 1").fetchall(), q.replace(T.name, 'T'), '\n   ', got)
        elif want != got: bad += 1; print('BAD', q, duckdb.sql(f"select typeof(l), typeof(x) from '{q.split(chr(39) + T.name)[1].split(chr(39))[0].join([T.name, ''])}' limit 1").fetchall(), len(want), len(got), 'DuckDB', [w for w in want if w not in got][:2], 'ours', [g for g in got if g not in want][:2])
print(f'{SEED}: {N} queries, {both} refused by both, {theirs} only by DuckDB, {alone} only by us, {bad} bad'); sys.exit(bad > 0)
