# by_several.py BIN SEED N: random arg_min, arg_max, first and last by one to seven values of any type, of values and of structs,
# with nulls, NaN, both zeros, FILTER, GROUP BY of few to many groups, ROLLUP, UNION ALL, joins and little memory, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-several-'); db = duckdb.connect()
tables = []
for k in range(4):
    n, m = C([1, 3000, 30000, 120000]), R.randrange(1, 99999, 2)
    def col(e): return e if C([0, 1]) else f'CASE WHEN hash(i * {R.randrange(1, 99)}) % {C([2, 5, 50])} = 0 THEN NULL ELSE {e} END'
    h = lambda q: f'(hash(i * {R.randrange(1, 9999, 2)}) % {q})'
    path = f'{T}/t{k}.parquet'
    db.execute(f"""COPY (SELECT i, {h(C([1, 7, 900]))}::INT g, (i * {m} % {C([50, 5000, 40000])})::BIGINT k, {col(h(3) + '::INT')} a, {col(h(5) + '::BIGINT - 2')} b,
        {col(f"list_extract(['nan'::DOUBLE, 0.0, -0.0, 1.5, -2, 'infinity'::DOUBLE], 1 + {h(6)}::INT)")} d, {col(f"'t' || {h(C([3, 4000]))}")} s, {col(f"list_extract(['', 'é', 'e', 'ee', '日本'], 1 + {h(5)}::INT)")} z,
        {col(f"DATE '2024-01-01' + {h(4)}::INT")} t, {col(f"{h(3)}::HUGEINT * 100000000000000000000 - 1")} w, {col(f"{h(2)} = 1")} o, {col(f"[{h(3)}::INT, NULL, {h(2)}::INT]")} l
        FROM range({n}) r(i)) TO '{path}' (ROW_GROUP_SIZE {C([2048, 20000, 122880])}{C(['', ', DICTIONARY_SIZE_LIMIT 1'])})""")
    tables.append(f"'{path}'")
COLS = ['a', 'b', 'd', 's', 'z', 't', 'w', 'o', 'l', 'a + b', "coalesce(b, 0)", "coalesce(s, '')", "s || 'x'", 'upper(z)', 'a + 0.5', '3', "{'x': a, 'y': z}"]
def value():
    one = lambda: C(COLS + ['i', 'i', 'k'])
    if R.random() < .5: return one()
    return '{' + ', '.join(f"'f{j}': {one()}" for j in range(R.randrange(1, 9))) + '}'
def call(keys):
    f = C(['', '', f' FILTER (WHERE i % {C([2, 1000])} = 0)', ' FILTER (WHERE a = 1)', ' FILTER (WHERE false)'])
    if C([0, 1]):
        by = keys[0] if len(keys) == 1 else '(' + ', '.join(keys) + ')' if C([0, 1]) else '{' + ', '.join(f"'k{j}': {x}" for j, x in enumerate(keys)) + '}'
        return f"{C(['arg_min', 'arg_max'])}({value()}, {by}){f}"
    return f"{C(['first', 'last'])}({value()} ORDER BY {', '.join(x + C(['', ' DESC']) + C(['', ' NULLS FIRST', ' NULLS LAST']) for x in keys)}){f}"
def query():
    # The last one tells all rows apart, so that there is one answer.
    def keys(): return R.sample([c for c in COLS if c != '3'], R.randrange(0, 6)) + C([['i'], ['i'], ['7', 'i']])
    t = C(tables)
    # Both sides of a union or join may have a row with the same i, which its part tells apart.
    source = C([t, t, t, f'(SELECT * FROM {t} WHERE i % 2 = 0 UNION ALL SELECT * FROM {t} WHERE i % 2 = 1)', f'(SELECT x.*, y.g gg FROM {t} x JOIN (SELECT i, g FROM {C(tables)}) y ON x.i = y.i)', f'(SELECT * FROM {t} ORDER BY i LIMIT 2000)'])
    same = keys()
    aggs = [call(same if C([0, 1]) else keys()) for _ in range(R.randrange(1, 5))]
    aggs = [f'({a})::VARCHAR' for a in aggs] + C([[], ['count(*)', 'max(b)'], ['min(s)', 'count(DISTINCT a)'], ['sum(a)']])
    where = C(['', '', f'WHERE i % {C([2, 500])} = 1', 'WHERE b > 0', 'WHERE false'])
    by, shown = C([('', []), ('GROUP BY g', ['g']), ('GROUP BY k', ['k']), ('GROUP BY g, z', ['g', 'z']), ('GROUP BY k, i % 3', ['k', 'i % 3']), ('GROUP BY ROLLUP (g, o)', ['g', 'o', 'grouping(g, o)'])])
    order = f" ORDER BY {', '.join(str(j + 1) for j in range(len(shown)))}" if shown else ''
    return f"SELECT {', '.join(shown + aggs)} FROM {source} t {where} {by}{order}"
def norm(x): return 'NULL' if x is None else str(x).lower() if isinstance(x, bool) else str(x)
bad = 0
for _ in range(N):
    q, opts = query(), C([[], [], ['--workers', '1'], ['--memory', '1'], ['--memory', '8']])
    want = [[norm(v) for v in x] for x in db.execute(q).fetchall()]
    r = subprocess.run([BIN, '--no-init', '--temp', T, *opts, q], capture_output=True, text=True)
    if r.returncode and '--memory' in opts and 'out of memory' in r.stderr: continue
    got = [x or [''] for x in csv.reader(io.StringIO(r.stdout))][1:]
    # Rows whose keys are equal under ORDER BY don't occur, but zeros of either sign are printed as they are in the row.
    if r.returncode or got != want:
        bad += 1; at = next((j for j, (x, y) in enumerate(zip(got, want)) if x != y), None)
        print('BAD', opts, q, r.stderr[-300:], len(got), len(want), got[at] if at is not None else '', want[at] if at is not None else '', flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
