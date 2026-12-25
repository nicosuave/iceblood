"""Compares COUNT, MIN and MAX over whole tables, which come from what files say of themselves (pkg/engine/file_totals.blood), and
filters, orders and joins on columns without signs, whose bounds count since then (whole_bound in pkg/scan/unit.blood), with
DuckDB: python3 tests/sql-compare/file_totals.py BINARY SEED N
The files come from DuckDB and PyArrow, with nulls, only nulls, no rows, missing columns and numbers past the middle of their type."""
import csv, io, os, random, subprocess, sys, tempfile
from datetime import date, datetime, timedelta
from decimal import Decimal
import duckdb, pyarrow as pa, pyarrow.parquet as pq

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(SEED)
con = duckdb.connect()
place = tempfile.mkdtemp()
TYPES = {'i': pa.int64(), 'a': pa.uint8(), 'b': pa.uint16(), 'c': pa.uint32(), 'd': pa.uint64(), 'e': pa.int8(), 'f': pa.int32(), 'g': pa.date32(),
         'h': pa.timestamp('us'), 'm': pa.timestamp('ms'), 'n': pa.timestamp('ns'), 'p': pa.decimal128(12, 2), 'q': pa.decimal128(30, 3), 'r': pa.float64(), 's': pa.string(), 't': pa.bool_()}

def value(c, wild):
    t = rnd.random()
    if c in 'abcd':
        most = {'a': 255, 'b': 65535, 'c': 2**32 - 1, 'd': 2**64 - 1}[c]
        return rnd.choice([rnd.randint(0, 100), rnd.randint(0, most), most, most // 2, most // 2 + 1]) if wild else rnd.randint(20, 90)
    if c == 'e': return rnd.randint(-128, 127)
    if c in 'fi': return rnd.randint(-2**31, 2**31 - 1) if wild else rnd.randint(-50, 50)
    if c == 'g': return date(1960, 1, 1) + timedelta(days=rnd.randint(0, 30000))
    if c in 'hmn': return datetime(1960, 1, 1) + timedelta(milliseconds=rnd.randint(0, 3 * 10**12))
    if c == 'p': return Decimal(rnd.randint(-10**9, 10**9)) / 100
    if c == 'q': return Decimal(rnd.randint(-10**20, 10**20)) / 1000
    if c == 'r': return rnd.choice([rnd.uniform(-9, 9), float('nan')]) if t < .1 else rnd.uniform(-9, 9)
    if c == 's': return ''.join(rnd.choice('abé ') for _ in range(rnd.randint(0, 90)))
    return t < .5

def table(k):
    """A folder of files, some columns of which are missing in some."""
    folder = os.path.join(place, f't{k}')
    os.mkdir(folder)
    lacking, wild = rnd.random() < .3, rnd.random() < .5
    for j in range(rnd.choice([1, 2, 5, 70])):
        n = rnd.choice([0, 1, 10, 300]) if j else 300
        cols = [c for c in TYPES if j == 0 or not lacking or c == 'i' or rnd.random() < .8]
        share = rnd.choice([0, 0, .2, 1]) if j else .1
        t = pa.table({c: pa.array([None if rnd.random() < share else value(c, wild and rnd.random() < .5) for _ in range(n)], TYPES[c]) for c in cols})
        path = os.path.join(folder, f'{j}.parquet')
        if rnd.random() < .5: con.execute(f"copy t to '{path}' (format parquet, row_group_size 2048)")
        else: pq.write_table(t, path, row_group_size=rnd.choice([50, 1000]), write_statistics=rnd.random() < .9, write_page_index=rnd.random() < .5)
    return f"read_parquet('{folder}/*.parquet'{', union_by_name=true' if lacking else ''})"

def told():
    c = rnd.choice(list(TYPES))
    x = rnd.choice([c, c, c] + ([f'{c} + 3', f'-{c}', f'{c}::double', f'2 * {c} - 1', f'{c} // 7', f'{c} % 5', f'abs({c})'] if c in 'cefi' else [])
        + ([f'make_date({c}::int)'] if c in 'abf' else []) + ([f'year({c})', f"date_trunc('month', {c})", f'{c}::date', f'month({c})', f"{c} + interval 1 month", f'epoch_ms({c}::timestamp)'] if c in 'ghm' else [])
        + ([f'round({c}, 1)', f'{c}::int'] if c == 'p' else []) + ([f'{c}::varchar', f'coalesce({c}, {c})']))
    return rnd.choice(['count(*)', f'count({c})', f'min({x})', f'max({x})', f'min({x})', f'max({x})', f'count({x})'])

def query(t):
    c = rnd.choice('abcd')
    v = value(c, rnd.random() < .5)
    aggs = ', '.join(told() for _ in range(rnd.randint(1, 4)))
    return rnd.choice([
        f'select {aggs} from {t}', f'select {aggs} from {t}', f'select {aggs} from {t}',
        f'select {aggs} from (select * from {t}) where true',
        f'select {aggs} from {t} where {c} {rnd.choice(["<", ">", "=", "<>", ">="])} {v}',
        f'select count(*), min(i), max(i) from {t} where {c} between {v // 2} and {v}',
        f'select {c} from {t} where {c} is not null order by {c} {rnd.choice(["", "desc"])} limit {rnd.randint(1, 9)}',
        f'select {aggs}, sum(i) from {t}',
        f'select count(*) from {t} where i > (select min(f) from {t})',
        f'select {aggs} from {t} union all select {aggs} from {t} where i > 0',
        f'select count(*) from {t} x join (select max({c}) z from {t}) on x.{c} = z',
        f'select min({c}), count(*) from {t} group by i % 3 order by all',
    ])

def shown(x):
    return '' if x is None else str(x).lower() if isinstance(x, bool) else 'nan' if x != x else str(x)

wrong = refused = 0
tables = [table(k) for k in range(8)]
for _ in range(N):
    q = query(rnd.choice(tables))
    # Both as text, as Python shows some values in its own way.
    try: want = [tuple(shown(x) for x in r) for r in con.execute(f'select columns(*)::varchar from ({q})').fetchall()]
    except duckdb.Error as e: want = None
    r = subprocess.run([BIN, '--no-init', '--workers', rnd.choice(['1', '4']), f'select columns(*)::varchar from ({q})'], capture_output=True, text=True)
    got = [tuple('' if x == 'NULL' else x for x in row or ['']) for row in csv.reader(io.StringIO(r.stdout, newline=''))][1:] if r.returncode == 0 else None
    if want is None and got is None: refused += 1
    elif got is None or want is None or (got if 'limit' in q else sorted(got)) != (want if 'limit' in q else sorted(want)):
        wrong += 1
        print('WRONG', q, r.stderr[:200], 'got', (got or [])[:3], 'want', (want or [])[:3])
print(f'seed {SEED}: {N} queries, {wrong} wrong, {refused} refused by both')
sys.exit(wrong > 0)
