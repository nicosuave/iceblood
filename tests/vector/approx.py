# approx.py BIN LAKE SEED N: a random table that is filled, indexed, added to, deleted from and reindexed in turn, with N searches
# through its vector indexes, each compared with the exact search (which mix.py compares with DuckDB). Whatever an index misses, a
# search gives as many rows, in order, each with its right distance and one that passes the filter; and where every row is a candidate it gives the exact answer.
import os, sys, subprocess, csv, io, random, shutil
B, L, S, N = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]); R = random.Random(S); T = f'approx{S}'
shutil.rmtree(f'{L}/{T}', ignore_errors=True)
D = R.choice([1, 3, 8, 37, 64, 100, 200]); few = R.random() < .3; typ = R.choice(['float', 'float', 'double'])
centers = [[R.gauss(0, 4) for _ in range(D)] for _ in range(R.choice([1, 5, 30]))]
def run(q, may=False):
    with open(f'{L}/{T}.sql', 'w') as f: f.write(q)
    p = subprocess.run([B, '--folder', L, '--file', f'{L}/{T}.sql'], capture_output=True, text=True)
    if p.returncode:
        if may and 'not supported yet' in p.stderr: return None
        print('FAILED', q[:300], p.stderr[-300:]); sys.exit(1)
    return [tuple(None if x in ('', 'NULL') else float(x) for x in r) for r in list(csv.reader(io.StringIO(p.stdout)))[1:]] if q.startswith('select') else True
def vec():
    c = R.choice(centers); q = R.random()
    if few: return [float(R.randint(-1, 1)) for _ in range(D)]
    if q < .02: return [0.0] * D
    if q < .03: return [1e30] + [0.0] * (D - 1)
    return [round(R.gauss(x, 1), 3) for x in c]
def text(v): return 'null' if v is None else '[' + ', '.join(map(repr, v)) + ']'
at = 0
def insert():
    global at
    n = R.choice([1, 30, 300, 1500]) if D < 50 else R.choice([1, 30, 200])
    run(f'insert into {T} values ' + ', '.join(f'({at + i}, {text(None if R.random() < .05 else vec())})' for i in range(n))); at += n
run(f'create table {T} (id bigint, v {typ}[])'); insert(); run(f'insert into {T} values (-1, {text([1.0] * D)})')
if R.random() < .5: insert()
have = R.sample(['l2', 'cosine', 'ip'], R.randint(1, 3))
for m in have: run(f"create index on {T} using ivf (v) with (metric = '{m}'" + R.choice(['', f', lists = {R.randint(1, 60)}']) + R.choice(['', ', vectors = false']) + ')')
F = [('list_distance', ''), ('list_cosine_distance', ''), ('list_cosine_similarity', 'desc'), ('list_inner_product', 'desc'), ('list_negative_inner_product', '')]
def same(a, b): return a == b or (a is not None and b is not None and a != a and b != b)
bad = 0; full = 0; hit = [0, 0]
for i in range(N):
    q = R.random()
    if q < .1: insert()
    elif q < .2: run(f'reindex {T}')
    elif q < .3: run(f'delete from {T} where id % {R.randint(2, 9)} = {R.randint(0, 3)}', True)
    f, way = R.choice(F); k = R.choice([1, 3, 10, 50, 400]); off = R.choice([0, 0, 0, 5]); lists = R.choice([0, 1, 3, 20, 5000]); u = text(vec())
    where = R.choice([''] * 4 + [' where id % 3 = 1', ' where v is not null', f' where id % {R.randint(2, 40)} = 1 and v is not null', f' where id < {R.randint(0, at)}', f' where id between {at // 3} and {at // 3 + 20} and id % 2 = 0', f' where id % 7 <> 2 and id > {R.randint(0, at)}', f' where {f}(v, {u}) > 1'])
    got = run(f'select id, approx_{f}(v, {u}{f', {lists}' if lists else ''}) as x from {T}{where} order by x {way} nulls last limit {k} offset {off}')
    want = run(f'select id, {f}(v, {u}) as x from {T}{where} order by x {way} nulls last limit {k} offset {off}')
    true = dict(run(f'select id, {f}(v, {u}) from {T}{where}'))
    ok = len(got) == len(want) and len({r[0] for r in got}) == len(got) and all(r in true and same(x, true[r]) for r, x in got)
    xs = [x for _, x in got if x is not None and x == x]; ok = ok and xs == sorted(xs, reverse=way == 'desc')
    # Every list, and every row that isn't deleted ranked by its exact distance: the least number that the error bound can ask for. A null, and a distance of 0 / 0, no index knows of. That there is a vector is no filter for it.
    if '(v' in where or (lists == 5000 and max(30, 2 * (k + off)) >= len(true)):
        full += 1; ok = ok and all(same(a[1], b[1]) for a, b in zip(got, want))
    elif want: hit[0] += len(set(got) & set(want)); hit[1] += len(want)
    if not ok: bad += 1; print('DIFF', S, f, way, k, off, lists, where, len(true), 'got', got[:3], len(got), 'want', want[:3], len(want), [(a, b) for a, b in zip(got, want) if not same(a[1], b[1])][:2])
print(S, f'{bad} bad of {N}, {full} compared whole; the others found {hit[0]} of {hit[1]}')
os.remove(f'{L}/{T}.sql')
if not bad: shutil.rmtree(f'{L}/{T}', ignore_errors=True)
