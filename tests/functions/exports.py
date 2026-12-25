"""EXPORT DATABASE and IMPORT DATABASE, exchanged with DuckDB 2.0.1.

exports.py BINARY SEED N [duckdb]. Each round makes a random database with the same statements in both engines: schemas, types, sequences,
tables with nested columns, NOT NULL and defaults, macros, views on views, comments. Both export it as CSV, Parquet or JSON with random
options, and both import both exports. The tables, views, macros and sequences of all four imports have to answer as the first database did,
in DuckDB's words.
"""
import collections, csv, io, os, random, re, shutil, subprocess, sys, tempfile

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
DUCK = sys.argv[4] if len(sys.argv) > 4 else 'duckdb'
R = random.Random(SEED)
D = tempfile.mkdtemp(prefix='iceblood-exports-')
TEXTS = ["'x'", "''", "'NULL'", "'null'", "'a,b'", "'a|b'", "'say \"hi\"'", "'it''s'", "'two\nlines'", "'ü €'", "' space '", "'\\'", "'#c'", "'[1]'", "'{''a'': 1}'", "'1.50'"]
SCALARS = {
    'INTEGER': lambda: str(R.randint(-2**31, 2**31 - 1)), 'BIGINT': lambda: str(R.randint(-2**62, 2**62)), 'DOUBLE': lambda: R.choice(['1.5', '-2.25', '1e300', "'nan'::DOUBLE", "'inf'::DOUBLE", '0.1']),
    'VARCHAR': lambda: R.choice(TEXTS), 'BOOLEAN': lambda: R.choice(['true', 'false']), 'DATE': lambda: f"DATE '{R.choice(['0001', '1969', '2024'])}-0{R.randint(1, 9)}-11'",
    'TIMESTAMP': lambda: f"TIMESTAMP '2024-02-0{R.randint(1, 9)} 11:22:33.{R.choice(['5', '000001', '0'])}'", 'TIME': lambda: "TIME '23:59:59.25'",
    'DECIMAL(9,2)': lambda: f'{R.randint(-9999, 9999)}.{R.randint(10, 99)}', 'UUID': lambda: "'%032x'::UUID" % R.getrandbits(128), 'BLOB': lambda: R.choice(["'\\xAA\\x00b'::BLOB", "''::BLOB", "'abc'::BLOB"]),
    'TIMESTAMP WITH TIME ZONE': lambda: f"TIMESTAMPTZ '2024-07-0{R.randint(1, 9)} 01:02:03+00'",
}
NAMES = ['plain', 'Mixed Case', 'select', 'with "quote"', 'ünï', 'a-b', 'a_b', 'dot.ted']


def quoted(s): return '"' + s.replace('"', '""') + '"'


def placed(space, name): return quoted(name) if space == 'main' else f'{quoted(space)}.{quoted(name)}'


def run(cmd, sql):
    p = os.path.join(D, 'q.sql')
    open(p, 'w').write(sql)
    r = subprocess.run(cmd + [p], capture_output=True, text=True, cwd=D, timeout=120)
    return r.returncode, r.stdout, re.sub(r'time_us=\d+\n', '', r.stderr)


def ours(folder, sql): return run([BIN, '--folder', folder, '--file'], sql)


def duck(sql): return run([DUCK, '-no-agent', '-csv', '-f'], sql)


class Typ:
    def __init__(s, depth, named):
        s.kind = R.choice(['scalar'] * 5 + (['struct', 'list', 'map'] if depth < 2 else []) + (['enum'] if named and depth == 0 else []))
        s.scalar = R.choice(list(SCALARS))
        n = {'struct': R.randint(1, 3), 'list': 1, 'map': 1}.get(s.kind, 0)
        s.parts = [Typ(depth + 1, named) for _ in range(n)]
        s.fields = R.sample(['p', 'Q q', 'r'], n) if s.kind == 'struct' else []

    def text(s):
        if s.kind == 'enum': return 'mood'
        if s.kind == 'struct': return 'STRUCT(' + ', '.join(f'{quoted(f)} {p.text()}' for f, p in zip(s.fields, s.parts)) + ')'
        if s.kind == 'list': return s.parts[0].text() + '[]'
        if s.kind == 'map': return f'MAP(VARCHAR, {s.parts[0].text()})'
        return s.scalar

    def value(s, full=False):
        if not full and R.random() < 0.15: return 'NULL'
        if s.kind == 'enum': return R.choice(["'sad'", "'ok'", "'so, so'"])
        if s.kind == 'struct': return '{' + ', '.join(f"'{f}': {p.value()}" for f, p in zip(s.fields, s.parts)) + '}'
        if s.kind == 'list': return '[' + ', '.join(s.parts[0].value() for _ in range(R.randint(0, 3))) + ']'
        if s.kind == 'map': return 'MAP {' + ', '.join(f"'k{i}': {s.parts[0].value()}" for i in range(R.randint(1, 2))) + '}'
        return SCALARS[s.scalar]()


def database():
    """Statements that make it, and queries that show it."""
    make, ask = [], []
    spaces = ['main'] + R.sample(['s1', 'Other One'], R.randint(0, 2))
    for s in spaces[1:]: make.append(f'CREATE SCHEMA {quoted(s)}')
    named = R.random() < 0.4
    if named: make.append("CREATE TYPE mood AS ENUM ('sad', 'ok', 'so, so')")
    seqs = R.randint(0, 2)
    for i in range(seqs):
        step = R.choice([1, 3, -2])
        make.append(f'CREATE SEQUENCE sq{i} INCREMENT BY {step} ' + ('MINVALUE -20 MAXVALUE -1 START -3' if step < 0 else 'MINVALUE 2 MAXVALUE 9 START 4') + R.choice(['', ' CYCLE']))
        for _ in range(R.randint(0, 1)): make.append(f"SELECT nextval('sq{i}')")
        ask.append(f"SELECT nextval('sq{i}') AS n")
    readable, notes = [], []
    for name in R.sample(NAMES, R.randint(1, 4)):
        at = placed(R.choice(spaces), name)
        cols = [(c, Typ(0, named), R.random() < 0.2, R.random() < 0.15) for c in R.sample(['id', 'Col B', 'c,d', 'order', 'e'], R.randint(1, 4))]
        defs = [f'{quoted(c)} {t.text()}' + (' NOT NULL' if must else '') + (f' DEFAULT {SCALARS[t.scalar]()}' if init and t.kind == 'scalar' and t.scalar in ('INTEGER', 'VARCHAR', 'BOOLEAN') else '') for c, t, must, init in cols]
        # Defaults need this version in iceblood, and DuckDB has no such option.
        make.append(('three', f'CREATE TABLE {at} (' + ', '.join(defs) + ')') if any(' DEFAULT ' in d for d in defs) else f'CREATE TABLE {at} (' + ', '.join(defs) + ')')
        rows = R.choice([0, 1, 5, 40])
        if rows: make.append(f'INSERT INTO {at} VALUES ' + ', '.join('(' + ', '.join(t.value(must) for _, t, must, _ in cols) + ')' for _ in range(rows)))
        readable.append((at, [c for c, *_ in cols]))
        if R.random() < 0.3: notes.append(f"COMMENT ON TABLE {at} IS {R.choice(TEXTS[:1] + TEXTS[6:10])}")
        if R.random() < 0.3: notes.append(f"COMMENT ON COLUMN {at}.{quoted(cols[0][0])} IS {R.choice(TEXTS[:1] + TEXTS[6:10])}")
    if R.random() < 0.4:
        at = placed(R.choice(spaces), 'twice')
        make.append(f'CREATE MACRO {at}(x, y := 2) AS x * y')
        ask.append(f'SELECT {at}(4) AS a, {at}(4, y := 5) AS b')
        if R.random() < 0.5:
            notes.append(f"COMMENT ON MACRO {at} IS {R.choice(TEXTS[6:10])}")
            ask.append("SELECT comment FROM duckdb_functions() WHERE function_name = 'twice'")
    if R.random() < 0.3:
        make.append('CREATE MACRO firsts(n) AS TABLE SELECT i FROM range(n) t(i)')
        ask.append('SELECT i FROM firsts(3) ORDER BY i')
    # The names come in falling order, so that a view is listed before those it reads.
    for i in range(R.randint(0, 3)):
        at, cols = R.choice(readable)
        v = placed(R.choice(spaces), f'v{9 - i}')
        make.append(f'CREATE VIEW {v} AS SELECT {", ".join(map(quoted, cols))}, {quoted(cols[0])} IS NULL AS n{i} FROM {at}')
        readable.append((v, cols + [f'n{i}']))
    make += notes
    for at, cols in readable: ask.append(f'SELECT {", ".join(f'{quoted(c)}::VARCHAR AS t{i}' for i, c in enumerate(cols))} FROM {at} ORDER BY ALL')
    ask.append("SELECT table_name, comment FROM duckdb_tables() WHERE comment IS NOT NULL ORDER BY ALL")
    ask.append("SELECT table_name, column_name, is_nullable, comment FROM duckdb_columns() WHERE table_name IN (SELECT table_name FROM duckdb_tables()) ORDER BY table_name, column_index")
    return make, ask


def script(make, for_us):
    out = []
    for m in make:
        if isinstance(m, tuple): m = m[1] + (" WITH ('format-version' = 3)" if for_us else '')
        out.append(m)
    return ''.join(m + ';\n' for m in out)


def shown(out): return list(csv.reader(io.StringIO(out)))


SET = "SET TimeZone = 'UTC';\n"
count = {'exports': 0, 'imports': 0, 'refused by both': 0, 'DuckDB refuses its own': 0, 'DuckDB changes in its own': 0, 'bad': 0}
why = collections.Counter()
for n in range(N):
    make, ask = database()
    form = R.choice(['csv', 'csv', 'parquet', 'json'])
    more = {'csv': ['', ", DELIMITER '|'", ", HEADER false", ", NULLSTR 'nil'", ", QUOTE ''''", ", COMPRESSION gzip"], 'parquet': ['', ', COMPRESSION zstd'], 'json': ['', ', COMPRESSION gzip']}[form]
    options = f'(FORMAT {form}{R.choice(more)})'
    for d in ('db', 'by_us', 'by_duck', 'in1', 'in2'): shutil.rmtree(os.path.join(D, d), ignore_errors=True)
    for d in ('db', 'in1', 'in2'): os.mkdir(os.path.join(D, d))
    questions = ''.join(f"SELECT '-- {i}' AS mark;\n{q};\n" for i, q in enumerate(ask))
    problems = []
    us = ours('db', SET + script(make, True) + f"EXPORT DATABASE 'by_us' {options};")
    them = duck(SET + script(make, False) + f"EXPORT DATABASE 'by_duck' {options};\n.print =====\n" + questions)
    if us[0] and them[0]:
        count['refused by both'] += 1
        why['refused by both', them[2].strip()[:100]] += 1
        continue
    if us[0]: problems.append('iceblood: ' + us[2][:600])
    if them[0]: problems.append('DuckDB: ' + them[2][:600])
    if not problems:
        count['exports'] += 1
        first = shown(them[1].split('=====\n', 1)[1])
        asked = SET + "IMPORT DATABASE '{}';\nSELECT '=====' AS m;\n" + questions
        # What DuckDB loses in its own export, such as comments, nobody can read from it.
        code, out, err = duck(asked.format('by_duck'))
        own = shown(out.split('=====\n', 1)[-1])
        if code:
            count['DuckDB refuses its own'] += 1
            why['DuckDB refuses its own', err.strip()[:100]] += 1
        elif own != first: count['DuckDB changes in its own'] += 1
        for who, by, want in (('DuckDB', 'by_us', first), ('iceblood', 'by_us', first), ('iceblood', 'by_duck', own)):
            if by == 'by_duck' and code: continue
            sql = asked.format(by)
            c, out, err = duck(sql) if who == 'DuckDB' else ours('in1' if by == 'by_us' else 'in2', sql)
            count['imports'] += 1
            got = shown(out.split('=====\n', 1)[-1])
            if c or got != want:
                other = next((f'{a} for {b}' for a, b in zip(got, want) if a != b), f'{len(got)} rows for {len(want)}')
                problems.append(f'{who} imports {by}: {err[:500] if c else other}')
    if problems:
        count['bad'] += 1
        keep = os.path.join(D, f'bad{n}')
        shutil.copytree(D, keep, ignore=lambda d, names: [x for x in names if x.startswith('bad')])
        open(os.path.join(keep, 'make.sql'), 'w').write(script(make, False))
        print(f'---- {n} {options} {keep}')
        for p in problems: print('  ', p)
print(f'seed {SEED}:', ', '.join(f'{v} {k}' for k, v in count.items()))
for (what, text), k in why.items(): print(f'  {what}, {k}: {text}')
if not count['bad']: shutil.rmtree(D)
sys.exit(1 if count['bad'] else 0)
