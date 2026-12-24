# few_valid.py BIN SEED N: random aggregates of which each takes few, some, most or none of the rows, by FILTER, CASE or null values, of every
# numeric type, with nulls, NaN, infinities, both zeros and sums that need 128 bits, over no to many groups, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-few-'); db = duckdb.connect()
tables = []
for k in range(4):
    n = C([1, 63, 64, 65, 2049, 50000, 200000]); h = lambda q: f'(hash(i * {R.randrange(1, 9999, 2)}) % {q})'
    some = lambda e: C([e, f'CASE WHEN {h(C([2, 40, 3000]))} {C(["=", "<>"])} 0 THEN {e} END'])
    path = f'{T}/t{k}.parquet'
    # Doubles are multiples of a quarter, so that their sums don't depend on the order.
    db.execute(f"""COPY (SELECT i, {h(C([1, 60, 5000]))}::INT g, {h(100)}::INT c, {some(h(1000) + '::INT - 500')} a, {some(h(1 << 40) + '::BIGINT - 500000000000')} b,
        {some('(' + h(1 << 62) + ')::BIGINT * ' + C(['1', '-2']))} big, {some(h(4000) + '::DOUBLE / 4 - 500')} d, {some(f"list_extract(['nan'::DOUBLE, 0.0, -0.0, 1.5, 'infinity'::DOUBLE, '-infinity'::DOUBLE], 1 + {h(6)}::INT)")} e,
        {some(f"TIMESTAMP '2024-01-01' + to_seconds({h(9999999)}::BIGINT)")} t, {some(h(100000) + '::DECIMAL(18, 2)')} m, {some(h(300) + '::HUGEINT * 100000000000000000000')} w, {some(h(2) + ' = 1')} o, {some("'s' || " + h(900))} s
        FROM range({n}) r(i)) TO '{path}' (ROW_GROUP_SIZE {C([2048, 20000, 122880])})""")
    tables.append(f"'{path}'")
def cond(): return C([f'c = {R.randrange(100)}', f'c < {C([1, 5, 30, 34, 60, 99])}', f'c = {R.randrange(100)} AND a > 0', 'c < 0', 'o', 'a IS NULL', f'c <> 7 AND d < {R.randrange(-500, 500)}', "s = 's7'", f'i % {C([50, 5000])} = 0'])
def agg():
    f, x = C([('sum', 'abdmw'), ('sum', 'abdm'), ('min', 'abdemtws'), ('max', 'abdemtws'), ('count', 'abdemts'), ('avg', 'ad'), ('sum', ['big']), ('min', ['big']), ('count', ['DISTINCT a']), ('bool_or', 'o')])
    x = C(x); p = cond()
    if 'DISTINCT' in x or R.random() < .5: return f'{f}({x}) FILTER (WHERE {p})'
    return f'{f}(CASE WHEN {p} THEN {x} END)' if R.random() < .8 else f'{f}({x})'
def query():
    by = C([[], [], ['g'], ['g'], ['c'], ['g', 'o'], ['i % 7'], ['s']])
    aggs = [agg() for _ in range(R.randrange(1, 12))] + C([[], ['count(*)']])
    t = C(tables); s = C([t, t, f'(SELECT * FROM {t} WHERE c < 90)', f'(SELECT * FROM {t} UNION ALL SELECT * FROM {t})'])
    if by and R.random() < .2: return f"SELECT {', '.join(by + aggs)}, grouping({', '.join(by)}) z FROM {s} t GROUP BY ROLLUP ({', '.join(by)}) ORDER BY z, {', '.join(str(j + 1) for j in range(len(by)))}"
    return f"SELECT {', '.join(by + aggs)} FROM {s} t" + (f" GROUP BY {', '.join(by)} ORDER BY {', '.join(str(j + 1) for j in range(len(by)))}" if by else '')
def norm(x):
    if x is None or x == 'NULL' or x == '': return None
    try: v = float(x)
    except (ValueError, TypeError): return str(x).lower()
    return 'nan' if v != v else v
def same(x, y): return x == y or isinstance(x, float) and isinstance(y, float) and abs(x - y) <= 1e-12 * max(abs(x), abs(y))
bad = 0
for _ in range(N):
    q, opts = query(), C([[], [], ['--workers', '1'], ['--memory', '2']])
    want = [[norm(str(v) if v is not None else None) for v in x] for x in db.execute(q).fetchall()]
    r = subprocess.run([BIN, '--no-init', '--temp', T, *opts, q], capture_output=True, text=True)
    if r.returncode and '--memory' in opts and 'out of memory' in r.stderr: continue
    got = [[norm(v) for v in (x or [''])] for x in csv.reader(io.StringIO(r.stdout))][1:]
    if r.returncode or len(got) != len(want) or any(len(x) != len(y) or not all(map(same, x, y)) for x, y in zip(got, want)):
        bad += 1; at = next(((x, y) for x, y in zip(got, want) if x != y), '')
        print('BAD', opts, q, r.stderr[-300:], len(got), len(want), at, flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
