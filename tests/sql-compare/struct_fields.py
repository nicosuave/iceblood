# struct_fields.py BIN SEED N: count(DISTINCT s), GROUP BY s, max(s) and min(s) of structs and rows made of columns of every width, floats,
# decimals, timestamps, dates, texts and booleans with nulls, or stored in the file, with FILTER, keys and other aggregates, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-structs-'); db = duckdb.connect()
COLS = {'i8': 'TINYINT', 'i16': 'SMALLINT', 'i32': 'INTEGER', 'i64': 'BIGINT', 'u8': 'UTINYINT', 'u16': 'USMALLINT', 'u32': 'UINTEGER', 'u64': 'UBIGINT', 'f': 'FLOAT', 'd': 'DOUBLE', 'm': 'DECIMAL(9, 2)'}
def number(c, k):
    low = '- 60' if c[0] in 'ifdm' else ''
    top = {'u64': '18446744073709551000', 'u32': '4294967000', 'i64': '-9223372036854775000', 'i32': '-2147483000'}.get(c)
    v = f'(n * {7919 + 2 * k} % 100 {low})'
    if top: v = f'CASE WHEN n % 9 = 2 THEN {top}::{COLS[c]} + (n % 5)::{COLS[c]} ELSE {v}::{COLS[c]} END'
    if c in 'fd': v = f"CASE WHEN n % 97 = 1 THEN 'nan' WHEN n % 97 = 2 THEN '-inf' WHEN n % 97 = 3 THEN '-0.0' WHEN n % 97 = 4 THEN '0' ELSE ({v} / 8.0)::VARCHAR END"
    return f'CASE WHEN n % {11 + k} <> 3 THEN ({v})::{COLS[c]} END {c}'
for k, n in enumerate([50, 3000, 200_000]):
    db.execute(f"""COPY (SELECT *, {{a: i32, b: t}} s, CASE WHEN g % 3 <> 1 THEN {{x: u8, y: f, z: ts}} END o FROM (SELECT n % 13 g, {', '.join(number(c, i) for i, c in enumerate(COLS))}, CASE WHEN n % 7 <> 2 THEN 't' || n % 30 END t, n % 3 = 0 b,
        TIMESTAMP '2026-01-01' + INTERVAL 1 HOUR * (n % 40) ts, DATE '2026-01-01' + (n % 50)::INTEGER dd FROM range({n}) r(n))) TO '{T}/t{k}.parquet'""")
ALL = [*COLS, 't', 'b', 'ts', 'dd', 'g']
def made():
    if R.random() < .2: return C(['s', 'o'])
    xs = [C(ALL) if R.random() < .85 else C(['i32 + 1', 'u8::SMALLINT', 'i16 % 3', "i64::FLOAT", 'ts::TIMESTAMP_S', '1', 'length(t)::UTINYINT']) for _ in range(C([1, 2, 2, 3, 4]))]
    return '{' + ', '.join(f"'{chr(97 + i)}': {x}" for i, x in enumerate(xs)) + '}' if R.random() < .5 or len(xs) == 1 else '(' + ', '.join(xs) + ')'
def query():
    t = f"'{T}/t{C([0, 1, 1, 2])}.parquet'"; s = made(); key = C(['', '', 'g', 'b', 't']); by = f' GROUP BY {key}' if key else ''; first = f'{key}, ' if key else ''
    rest = ', '.join(['', *(C(['count(*)', 'sum(i32)', 'max(u64)', 'min(t)', 'count(i8)', 'median(i16)', f'count(DISTINCT {made()})']) for _ in range(C([0, 0, 1, 2])))])
    keep = C(['', '', ' WHERE i8 > 0', ' WHERE g > 90'])
    if R.random() < .5: return f'SELECT {first}count(DISTINCT {s}){C(["", "", " FILTER (b)"])} c{rest} FROM {t}{keep}{by}'
    if R.random() < .5: return f'SELECT s, count(*), sum(g) FROM (SELECT {s} s, g FROM {t}{keep}) GROUP BY s'
    return f'SELECT {first}{C(["max", "min"])}({s}){rest} FROM {t}{keep}{by}'
def same(x, y):
    if x == y: return True
    try: return abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), 1)
    except ValueError: return False
bad = refused = 0
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
    try: want = sorted(['NULL' if v is None else v.replace('-0.0', '0.0') for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error: refused += 1; continue
    p = subprocess.run([BIN, *C([[], [], ['--workers', '1']]), q], capture_output=True, text=True, timeout=300)
    got = sorted([v.replace('-0.0', '0.0') for v in g] or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    if p.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q, p.stderr[:300], [(g, w) for g, w in zip(got, want) if not all(map(same, g, w))][:1], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
sys.exit(bad > 0)
