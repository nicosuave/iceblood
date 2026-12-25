"""read_parquet, read_csv and read_json with the option schema, against DuckDB 2.0.1.

given_schema.py BINARY SEED N [duckdb]. Each call reads up to three random files of DuckDB whose columns differ in place, name, type and
presence, nested ones included, with a random schema by field id or by name. Parquet files with ids are written by both engines in turn.
Calls that DuckDB refuses are counted apart. So are those where a struct and its type in the schema have no field in common: iceblood refuses
them all, DuckDB only where the query reads the whole struct.
"""
import csv, io, os, random, subprocess, sys, tempfile

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
DUCK = sys.argv[4] if len(sys.argv) > 4 else 'duckdb'
R = random.Random(SEED)
D = tempfile.mkdtemp(prefix='iceblood-given-schema-')
# What a type can be read as.
AS = {'INTEGER': ['INTEGER', 'BIGINT', 'DOUBLE', 'VARCHAR', 'DECIMAL(9,2)'], 'BIGINT': ['BIGINT', 'INTEGER', 'VARCHAR'], 'DOUBLE': ['DOUBLE', 'INTEGER'],
      'VARCHAR': ['VARCHAR'], 'DATE': ['DATE', 'TIMESTAMP', 'VARCHAR'], 'BOOLEAN': ['BOOLEAN', 'INTEGER']}


def run(cmd, sql):
    p = os.path.join(D, 'q.sql')
    open(p, 'w').write(sql)
    r = subprocess.run(cmd + [p], capture_output=True, text=True, cwd=D, timeout=60)
    return r.returncode, r.stdout, r.stderr


def ours(sql):
    code, out, err = run([BIN, '--file'], sql)
    return code, out.split('time_us=')[0], err


def duck(sql): return run([DUCK, '-no-agent', '-csv', '-f'], sql)


def lines(s): return list(csv.reader(io.StringIO(s)))


class Col:
    """A column, or a part of one, that files have in some form."""
    ids = 0

    def __init__(s, name, depth):
        Col.ids += 1
        s.id, s.name = Col.ids, name
        s.kind = R.choice(['value'] * 4 + (['struct', 'struct', 'list', 'map'] if depth < 3 else []))
        s.typ = R.choice(list(AS))
        s.parts = {'value': [], 'struct': [Col(n, depth + 1) for n in 'pqr'[:R.randint(1, 3)]] if s.kind == 'struct' else [],
                   'list': [Col('element', depth + 1)] if s.kind == 'list' else [], 'map': [Col('key', 9), Col('value', depth + 1)] if s.kind == 'map' else []}[s.kind]
        if s.kind == 'map': s.parts[0].kind, s.parts[0].typ = 'value', 'VARCHAR'


class Made:
    """A column as one file has it."""

    def __init__(s, c, renames):
        s.c, s.name = c, c.name
        if renames and c.name not in ('element', 'key', 'value') and R.random() < 0.3: s.name = c.name + 'x'
        kids = list(c.parts)
        if c.kind == 'struct':
            kids = [k for k in kids if R.random() < 0.8] or kids[:1]
            R.shuffle(kids)
        s.parts = [Made(k, renames) for k in kids]

    def typ(s):
        k = s.c.kind
        if k == 'value': return s.c.typ
        if k == 'struct': return 'STRUCT(' + ', '.join(f'{p.name} {p.typ()}' for p in s.parts) + ')'
        if k == 'list': return s.parts[0].typ() + '[]'
        return f'MAP(VARCHAR, {s.parts[1].typ()})'

    def value(s, always=False):
        if not always and R.random() < 0.15: return 'NULL'
        k = s.c.kind
        if k == 'struct': return '{' + ', '.join(f"'{p.name}': {p.value()}" for p in s.parts) + '}'
        if k == 'list': return '[' + ', '.join(s.parts[0].value() for _ in range(R.randint(0, 3))) + ']'
        if k == 'map': return 'MAP {' + ', '.join(f"'k{i}': {s.parts[1].value()}" for i in range(R.randint(0, 2))) + '}'
        return {'INTEGER': lambda: str(R.randint(-50, 50)), 'BIGINT': lambda: str(R.randint(-99999, 99999)), 'DOUBLE': lambda: R.choice(['1.5', '-2.25', '100.0']),
                'VARCHAR': lambda: R.choice(["'x'", "'long text'", "''", "'ü'"]), 'DATE': lambda: f"DATE '2024-0{R.randint(1, 9)}-11'", 'BOOLEAN': lambda: R.choice(['true', 'false'])}[s.c.typ]()

    def field_id(s):
        if not s.parts: return str(s.c.id)
        return '{' + ', '.join([f'__duckdb_field_id: {s.c.id}'] + [f'{p.name}: {p.field_id()}' for p in s.parts]) + '}'


class Want:
    """A column of the schema."""

    def __init__(s, c, by_id, whole, new_name):
        s.c, s.by_id = c, by_id
        s.name = c.name + 'y' if new_name else c.name
        # Without children the parts are found by their names.
        s.children = whole and c.kind != 'value' and R.random() < 0.7
        kids = list(c.parts)
        if c.kind == 'struct':
            R.shuffle(kids)
            if s.children and R.random() < 0.4: kids.append(Col('n', 9))
        s.parts = [Want(k, by_id, s.children, s.children and by_id and c.kind == 'struct' and R.random() < 0.3) for k in kids]
        s.scalar = R.choice(AS[c.typ]) if c.name != 'key' else 'VARCHAR'
        s.other = R.choice(['7', 'NULL', 'NULL']) if s.scalar in ('INTEGER', 'BIGINT', 'DOUBLE', 'VARCHAR', 'DECIMAL(9,2)') and c.kind == 'value' else 'NULL'

    def typ(s):
        k = s.c.kind
        if k == 'value': return s.scalar
        if k == 'struct': return 'STRUCT(' + ', '.join(f'{p.name} {p.typ()}' for p in s.parts) + ')'
        if k == 'list': return s.parts[0].typ() + '[]'
        return f'MAP(VARCHAR, {s.parts[1].typ()})'

    def text(s):
        # DuckDB finds the elements of a list under this name.
        name = 'list' if s.c.name == 'element' else s.c.name
        key = str(s.c.id) if s.by_id else "'" + (name.upper() if R.random() < 0.2 else name) + "'"
        kids = ', children: MAP {' + ', '.join(p.text() for p in s.parts) + '}' if s.children else ', children: NULL' if R.random() < 0.3 else ''
        return f"{key}: {{name: '{s.name}', type: '{s.typ()}', default_value: {s.other}{kids}}}"


def paths(w, at):
    out = [at]
    if w.c.kind == 'struct':
        for p in w.parts: out += paths(p, f'{at}.{p.name}')
    return out


count = {'same': 0, 'refused by both': 0, 'DuckDB refuses': 0, 'no common field': 0, 'bad': 0, 'rows': 0}
for n in range(N):
    form = R.choice(['parquet', 'parquet', 'parquet', 'csv', 'json'])
    by_id = form == 'parquet' and R.random() < 0.6
    cols = [Col(x, 9 if form != 'parquet' else 0) for x in 'abcd'[:R.randint(1, 4)]]
    if form == 'json':
        for c in cols: c.typ = R.choice(['BIGINT', 'DOUBLE', 'BOOLEAN'])
    row = Col('id', 9)
    row.kind, row.typ, row.parts = 'value', 'BIGINT', []
    files, at = [], 0
    for f in range(R.randint(1, 3)):
        mine = [Made(c, by_id) for c in cols if R.random() < 0.75]
        R.shuffle(mine)
        rows = []
        for _ in range(R.randint(1, 6)):
            rows.append('SELECT ' + ', '.join([f'{at}::BIGINT AS id'] + [f'({m.value(form != "parquet")})::{m.typ()} AS {m.name}' for m in mine]))
            at += 1
        name = f'f{n}_{f}.{form}'
        ids = ', FIELD_IDS {' + ', '.join([f'id: {row.id}'] + [f'{m.name}: {m.field_id()}' for m in mine]) + '}' if by_id else ''
        sql = f"COPY ({' UNION ALL '.join(rows)}) TO '{name}' (FORMAT {form}{ids})"
        code, _, err = (ours if form == 'parquet' and R.random() < 0.3 else duck)(sql)
        if code: sys.exit(f'{sql}\n{err}')
        files.append(name)
    want = [Want(c, by_id, form == 'parquet', R.random() < 0.3) for c in cols if R.random() < 0.9]
    if R.random() < 0.3: want.append(Want(Col('e', 9), by_id, False, False))
    key = Want(row, by_id, False, False)
    key.scalar, key.other = 'BIGINT', 'NULL'
    want.insert(R.randint(0, len(want)), key)
    more = R.choice(['', ', filename = true', ', file_row_number = true' if form == 'parquet' else ''])
    call = f"read_{form}([{', '.join(repr(f) for f in files)}], schema = MAP {{{', '.join(w.text() for w in want)}}}{more})"
    all_paths = [p for w in want if w is not key for p in paths(w, w.name)]
    one = R.choice(all_paths) if all_paths else 'id'
    picked = R.sample(all_paths, min(2, len(all_paths)))
    for sql in (f'SELECT * FROM {call} ORDER BY id', f"SELECT {', '.join(['id'] + [f'{p}::VARCHAR AS v{i}' for i, p in enumerate(picked)])} FROM {call} WHERE {one} IS NOT NULL ORDER BY id",
                f"SELECT id FROM {call} WHERE {one}::VARCHAR >= '1' AND id > 0 ORDER BY id"):
        dc, d, de = duck(sql)
        oc, o, oe = ours(sql)
        if dc: count['refused by both' if oc else 'DuckDB refuses'] += 1; continue
        if oc and "can't become STRUCT" in oe: count['no common field'] += 1; continue
        same = False
        if oc == 0:
            a, b = lines(d), lines(o)
            same = a == b
            count['rows'] += max(len(a) - 1, 0)
        count['same' if same else 'bad'] += 1
        if not same: print('BAD', sql, '\n  duckdb  ', d[:700], '\n  iceblood', (o or oe)[:700])
print('seed', SEED, 'calls', N, count, 'files in', D)
sys.exit(count['bad'] > 0)
