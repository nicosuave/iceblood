"""json_lists.py BIN SEED N: casts of JSON at a path to lists and structs, `(j -> '$.tags')::text[]`, on their own, beside other paths into
the same document, through UNNEST and in groupings, over documents with escapes, blanks, nulls, wrong types and equal keys, against DuckDB.
Some tables have wrong types or text that isn't JSON, where both have to fail, or neither. Needs duckdb."""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice
wild = 0
gap = lambda: C(['', '', '', '', ' ', '\n '])

def text(): return '"' + C(['a', 'bb', 'tag', 'é', '', 'long text without an end ' * 2, 'x\\ty', 'q\\"q', '\\u00e9', '\\\\', '12', 'true']) + str(R.randrange(4)) + '"'
def number(): return C(['0', '1', '-7', '42', '3000000000', '1.5', '-0', '1e2', '123456789012345678'])
def value(): return C([text, text, number, lambda: 'null', lambda: 'true'])()
def array(f): return '[' + gap() + (gap() + ',' + gap()).join(f() for _ in range(C([0, 1, 2, 3, 12]))) + gap() + ']'
def small(): return str(R.randrange(-9, 99))
def item(): return '{' + ','.join(f'"{k}":{gap()}{f()}' for k, f in R.sample([('n', small), ('t', text), ('l', lambda: array(small))], C([1, 2, 3]))) + '}'
def field(k):
    f = {'tags': lambda: array(text), 'nums': lambda: array(small), 'items': lambda: array(item), 'mixed': lambda: array(value), 'name': text, 'n': small}[k]
    return f'"{k}"{gap()}:{gap()}' + (f() if R.random() > wild else C([value, lambda: 'null', lambda: '{}', lambda: '[]'])())
def doc():
    r = R.random()
    if r < 0.03: return None
    if r < 0.06: return C(['null', '[]', '{}', '"x"', '7'])
    keys = R.sample(['tags', 'nums', 'items', 'mixed', 'name', 'n'], C([1, 3, 5, 6]))
    if R.random() < 0.05: keys.append(keys[0])
    inner = '{' + (',' + gap()).join(field(k) for k in keys) + '}'
    return C([lambda: inner, lambda: inner[:-1] + (',' if keys else '') + '"in":' + inner + '}'])()

CASTS = [('tags', 'text[]'), ('tags', 'varchar[]'), ('nums', 'int[]'), ('nums', 'bigint[]'), ('nums', 'double[]'), ('nums', 'text[]'), ('mixed', 'text[]'), ('mixed', 'json[]'), ('items', 'json[]'),
         ('items', 'struct(n int, t text)[]'), ('items', 'struct(l int[], t text)[]')]
def cast(j):
    k, t = C(CASTS); at = C([f"'$.{k}'", f"'{k}'", f"'$.in.{k}'"]); e = C([f"{j} -> {at}", f"json_extract({j}, {at})"])
    return C([f"({e})::{t}", f"try_cast({e} as {t})"])
def query(t, j):
    a = cast(j); w = C(['true', 'true', 'i % 3 = 0', f"{j} ->> 'n' > '3'", 'i < 50'])
    beside = C([f"{j} ->> 'name'", f"{j} ->> '$.n'", f"len({cast(j)})", "i % 5"])
    return C([
        lambda: f"select i, ({a})::text from {t} where {w} order by i",
        lambda: f"select x::text, count(*) from (select unnest({a}) x from {t} where {w}) group by 1 order by 1 nulls last",
        lambda: f"select b, x::text, count(*) from (select {beside} b, unnest({a}) x from {t} where {w}) group by all order by 1 nulls last, 2 nulls last",
        lambda: f"select {beside} b, count(*), sum(len({a})), min(({a})[1]::text) from {t} where {w} group by 1 order by 1 nulls last",
        lambda: f"select i, {beside}, ({cast(j)})::text, ({a})::text from {t} where {w} order by i",
    ])()

norm = lambda v: 'NULL' if v is None else str(v)
c = duckdb.connect(); bad = both = same = 0
with tempfile.TemporaryDirectory() as d:
    tables = []
    for k in range(6):
        wild = 0 if k < 4 else 0.02
        rows = [(i, doc()) for i in range(C([200, 3000]))]
        if k == 5: rows[len(rows) // 2] = (len(rows) // 2, C(['{"tags":["a"', '{"tags":["a" "b"]}', 'x', '']))
        c.execute('create or replace table t(i bigint, j varchar)'); c.executemany('insert into t values (?, ?)', rows[:200])
        if len(rows) > 200: c.execute("insert into t select i + 200 * r, j from t, range(1, 15) s(r)")
        kind = 'varchar' if k == 5 else C(['varchar', 'json'])
        c.execute(f"copy (select i, j::{kind} j from t) to '{d}/{k}.parquet' (row_group_size {C([2048, 100000])})"); tables.append((f"'{d}/{k}.parquet'", C(['j', 'j::json'])))
    for _ in range(N):
        q = query(*C(tables))
        try: want = [[norm(v) for v in r] for r in c.execute(q).fetchall()]
        except duckdb.Error as e: want = str(e)
        r = subprocess.run([BIN, '--no-init', '--mode', 'csv', *C([[], ['--workers', '1']]), q], capture_output=True, text=True)
        got = list(csv.reader(io.StringIO(r.stdout)))[1:]
        if r.returncode and isinstance(want, str): both += 1
        elif r.returncode == 0 and got == want: same += 1
        else: bad += 1; print('BAD', q, r.stderr[-300:], [x for x in zip(got, want) if x[0] != x[1]][:2] if isinstance(want, list) else want[:300], len(got), flush=True)
print(f'seed {SEED}: {same} the same, {both} refused by both, {bad} different')
sys.exit(bool(bad))
