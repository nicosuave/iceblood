# cmp.py BIN LAKE SEED N: random distance queries over `small`, against DuckDB on the same data files.
# DuckDB 2.0.1 calls a null list from Parquet a vector with nulls in it, so it gets a table of its own.
import sys, subprocess, csv, io, glob, random, math, duckdb
B, L, S, N = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]); R = random.Random(S)
c = duckdb.connect(); c.sql(f"create table small as from read_parquet({sorted(glob.glob(L+'/small/data/**/*.parquet', recursive=True))!r})")
F = ['distance', 'cosine_distance', 'cosine_similarity', 'inner_product', 'dot_product', 'negative_inner_product', 'negative_dot_product']
def vec(k): return '[' + ', '.join(R.choice([str(R.randint(-5, 5)), f'{R.uniform(-9, 9):.3f}', '0']) for _ in range(k)) + ']' + R.choice(['::double[]', '::double[]', f'::double[{k}]::double[]'])
def expr():
    k, cols = R.choice([(5, 'abi'), (19, 'c')]); col = lambda: R.choice(cols) + '::double[]'
    x, y = col(), R.choice([col, lambda: vec(k)])()
    if R.random() < .5: x, y = y, x
    q = R.random()
    if q < .25: return f'({x} {R.choice(["<->", "<=>"])} {y})'
    return f'list_{R.choice(F)}({x}, {y})'
def query():
    e, w = expr(), R.choice(['', '', f' where g = {R.randint(0, 4)}', f' where {expr()} < {R.uniform(-1, 30):.2f}', f' where g < 3 and id > {R.randint(0, 2500)}'])
    q = R.random()
    if q < .5: return f'select id, {e} as d from small{w} order by d {R.choice(["", "desc"])} nulls last, id limit {R.randint(1, 40)}'
    if q < .7: return f'select g, count({e}), min({e}), max({e}) from small{w} group by g order by g'
    if q < .85: return f'select id, 1 - {e} + {expr()} from small{w} order by id limit 300'
    return f'select a.id, b.id, {e.replace("a::", "a.a::").replace("b::", "b.b::").replace("i::", "a.i::").replace("c::", "a.c::")} as d from small a join small b on a.id = b.id + 1 where a.g = 1 order by d nulls last, a.id limit 20'
def val(s):
    if s in ('', 'NULL'): return None
    try: return float(s)
    except ValueError: return s
def same(a, b):
    if isinstance(a, float) and isinstance(b, float): return a == b or (a != a and b != b) or abs(a - b) <= 1e-9 * max(1, abs(a), abs(b))
    return a == b
bad = 0
for i in range(N):
    q = query()
    p = subprocess.run([B, '--warehouse', L, q], capture_output=True, text=True)
    try: want = [tuple(None if x is None else float(x) for x in r) for r in c.sql(q).fetchall()]
    except Exception as e: want = str(e)
    if p.returncode or isinstance(want, str):
        if not (p.returncode and isinstance(want, str)): bad += 1; print('ERROR', q, p.stderr[-300:], str(want)[:300])
        continue
    got = [tuple(val(x) for x in r) for r in list(csv.reader(io.StringIO(p.stdout)))[1:]]
    if len(got) != len(want) or not all(same(x, y) for g, w in zip(got, want) for x, y in zip(g, w)): bad += 1; print('DIFF', q, got[:4], want[:4])
print(N, 'queries,', bad, 'bad')
