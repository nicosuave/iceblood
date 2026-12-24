# shown.py BIN SEED N [OTHER BIN]: random lists, maps and structs as text, in order, and the least and greatest, against DuckDB. With
# another build, both must also give the very same answers.
import collections, csv, io, random, subprocess, sys, duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
OTHER = sys.argv[4] if len(sys.argv) > 4 else None
R = random.Random(SEED)
con = duckdb.connect()
TEXTS = ["''", "'a'", "'it''s'", "'null'", "'NULL'", "'nul'", "'a b'", "' a'", "'a '", "'x,y'", "'a=b'", "'[z]'", "'{q'", "'back\\slash'", "'é日'", "'a:b'", "'\"q\"'",
         "'long text that has more than thirty-two bytes, and marks'", "'plain text without any mark at all but long'", "'(p)'", "chr(0) || 'z'", "'12345678' || chr(0) || '9'", "'tab' || chr(9)"]
SINGLES = {
    'VARCHAR': TEXTS, 'DOUBLE': ['0.0', '1.5', '1e300', '-2.25', '3', '1e-7', "'nan'", "'inf'"], 'INTEGER': ['0', '-7', '1000'],
    'BIGINT': ['(-9223372036854775808)', '9223372036854775807', '42'], 'BOOLEAN': ['true', 'false'], 'DATE': ["'2024-02-29'", "'0001-01-01'", "'1969-12-31'"],
    'TIMESTAMP': ["'2024-02-29 01:02:03.5'", "'1969-12-31 23:59:59'"], 'DECIMAL(9,2)': ['1.50', '(-0.01)', '1234567.89'],
    'HUGEINT': ['170141183460469231731687303715884105727', '(-5)', '0'], 'FLOAT': ['0.1', '(-3.5)', '1e10'], 'BLOB': ["'\\x00ab'", "'a,b'"],
    'JSON': ["'{\"a\":1}'", "'[1,null]'", "'\"s\"'", "'1'"],
}
FIELDS = {}


def a_type(depth):
    r = R.random()
    if depth == 0 or r < .35: return R.choice(['VARCHAR'] * 3 + list(SINGLES))
    if r < .6: return a_type(depth - 1) + '[]'
    if r < .75: return f'MAP(VARCHAR, {a_type(depth - 1)})'
    fields = [(n, a_type(depth - 1)) for n in R.sample(['a', 'b', 'it s', 'Z'], R.randrange(1, 4))]
    t = 'STRUCT(' + ', '.join(f'"{n}" {x}' for n, x in fields) + ')'
    FIELDS[t] = fields
    return t


def value(t):
    if R.random() < .12: return f'null::{t}'
    if t in SINGLES: return f'({R.choice(SINGLES[t])})::{t}'
    if t.endswith('[]'): return '[' + ', '.join(value(t[:-2]) for _ in range(R.randrange(4))) + f']::{t}'
    if t.startswith('MAP'): return 'map{' + ', '.join(f'{k}: {value(t[13:-1])}' for k in R.sample(TEXTS, R.randrange(3))) + f'}}::{t}'
    return '{' + ', '.join(f"'{n}': {value(x)}" for n, x in FIELDS[t]) + f'}}::{t}'


def ours(b, q):
    p = subprocess.run([b, '--no-init', q], capture_output=True)
    return p.stderr.decode() if p.returncode else list(csv.reader(io.StringIO(p.stdout.decode(), newline='')))[1:]


def duck(q):
    try: return [['NULL' if v is None else str(v) for v in r] for r in con.execute(q).fetchall()]
    except duckdb.Error as e: return str(e)


count = collections.Counter()
while count['types'] < N:
    t = a_type(3)
    if t in SINGLES: continue
    count['types'] += 1
    rows = ', '.join(f'({i}, {value(t)})' for i in range(12))
    asked = [f'select i, x::varchar from (values {rows}) v(i, x) order by i']
    if 'MAP' not in t and 'JSON' not in t: asked += [f'select i from (values {rows}) v(i, x) order by x nulls last, i', f'select max(x)::varchar, min(x)::varchar from (values {rows}) v(i, x)']
    for q in asked:
        o, d = ours(BIN, q), duck(q)
        if OTHER and ours(OTHER, q) != o: count['builds differ'] += 1; print('BUILDS', q)
        if isinstance(o, str) and isinstance(d, str): count['both fail'] += 1
        elif o == d: count['same'] += 1
        else:
            count['differ'] += 1
            if count['differ'] > 4: continue
            pairs = [(a, b) for a, b in zip(o, d) if a != b] if not isinstance(o, str) and not isinstance(d, str) else [(o, d)]
            print('BAD', t, q[:40], '\n  ours', str(pairs[0][0])[:400], '\n  duck', str(pairs[0][1])[:400])
print('seed', SEED, dict(count))
sys.exit(1 if count['differ'] or count['builds differ'] else 0)
