# outer_chains.py BIN SEED N: chains of LEFT, RIGHT, FULL, SEMI and ANTI joins over 3 to 6 inputs whose columns the WHERE clause asks to be null or not,
# beside NOT EXISTS, NOT IN and coalesce(), so that several outer joins of one query become anti or inner joins, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; D = tempfile.TemporaryDirectory(prefix='iceblood-outer-'); T = D.name; db = duckdb.connect(); db.execute('SET threads = 2')
SIZES = [6, 30, 30, 200, 3000, 0]
for i, n in enumerate(SIZES):
    db.execute(f"""COPY (SELECT CASE WHEN hash(n, {i}) % 13 = 0 THEN NULL ELSE (hash(n, 1, {i}) % {max(n, 1) * 2})::INTEGER END k, (hash(n, 2, {i}) % 5)::INTEGER g, CASE WHEN hash(n, 3, {i}) % 4 = 0 THEN NULL ELSE (hash(n, 4, {i}) % 50)::INTEGER END v,
        CASE WHEN hash(n, 5, {i}) % 6 = 0 THEN NULL ELSE 'w' || hash(n, 6, {i}) % 20 END s, n::INTEGER id FROM range({n}) r(n)) TO '{T}/t{i}.parquet'""")
def source(a):
    t = f"'{T}/t{R.randrange(len(SIZES))}.parquet'"
    return C([f'{t} {a}'] * 5 + [f'(FROM {t} WHERE g {C(["<", ">", "="])} {R.randint(0, 4)}) {a}', f'(SELECT k, g, v + 1 AS v, s, id FROM {t}) {a}', f'(SELECT k, min(g) g, max(v) v, min(s) s, count(*) id FROM {t} GROUP BY k) {a}', f'(SELECT id AS k, g, k AS v, s, v AS id FROM {t}) {a}', f'(SELECT DISTINCT k, g, NULL::INTEGER v, s, 7 id FROM {t}) {a}'])
def equal(a, b): return C([f'{a}.k = {b}.k'] * 6 + [f'{a}.k = {b}.k AND {a}.g = {b}.g', f'{a}.s = {b}.s AND {a}.g = {b}.g', f'{b}.k = {a}.v', f'{a}.k = {b}.k AND {b}.v > {R.randint(0, 40)}', f'{a}.k = {b}.k AND {a}.g < {R.randint(1, 4)}', f'{a}.k = {b}.k AND {a}.v <> {b}.v', f'{a}.k IS NOT DISTINCT FROM {b}.k', f'coalesce({a}.k, 1) = {b}.k', f'{a}.id < {b}.id AND {a}.k = {b}.v', f'{a}.k + 1 = {b}.k'])
def query():
    n = C([3, 3, 4, 4, 5, 6]); names = 'abcdef'[:n]; frm = source('a'); seen, hidden = ['a'], []
    for x in names[1:]:
        p = C(['LEFT'] * 9 + ['', 'RIGHT', 'FULL', 'SEMI', 'ANTI']); y = seen[0] if R.random() < .6 else C(seen)
        frm += f' {p} JOIN {source(x)} ON {equal(y, x)}'
        if p not in ('SEMI', 'ANTI'): seen.append(x)
    where = []
    for x in seen[1:]:
        r = R.random()
        if r < .55: where.append(f'{x}.{C(["k", "k", "k", "g", "v", "id", "s"])} IS NULL')
        elif r < .65: where.append(f'{x}.{C(["k", "g"])} IS NOT NULL')
        elif r < .7: where.append(f'coalesce({x}.g, -1) {C(["<", ">="])} 0')
        elif r < .75: where.append(f'({x}.k IS NULL OR {x}.g > 2)')
        elif r < .8: where.append(f'{x}.v IS DISTINCT FROM {seen[0]}.v')
    if R.random() < .2: y = C(seen); where.append(f"{C(['NOT ', ''])}EXISTS (FROM {source('z')} WHERE z.k = {y}.k)")
    if R.random() < .1: where.append(f"a.k NOT IN (SELECT z.k FROM {source('z')} WHERE z.k IS NOT NULL)")
    if R.random() < .15: y = C(seen); where.append(f"{y}.v {C(['<', '>=', '='])} {C(['ANY', 'ALL'])} (SELECT z.v FROM {source('z')} WHERE z.g = {C(['2', y + '.g'])})")
    R.shuffle(where); w = ' WHERE ' + ' AND '.join(where) if where else ''
    if R.random() < .4: return f'SELECT count(*), {", ".join(f"sum({x}.id), count({x}.k)" for x in seen)} FROM {frm}{w}'
    if R.random() < .2: return f'SELECT {C(seen)}.g z, count(*), sum(a.id) FROM {frm}{w} GROUP BY 1'
    return f'SELECT * FROM (SELECT {", ".join(f"{x}.{c}" for x in seen for c in R.sample(["k", "g", "v", "id", "s"], 2))} FROM {frm}{w}) LIMIT 5000'
def norm(rows): return sorted(['NULL' if v is None else str(v) for v in r] for r in rows)
def ours(q):
    try: p = subprocess.run([BIN, '--no-init', '--mode', 'csv', q], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired: return 1, [], 'no answer in 60 s'
    return p.returncode, norm(list(csv.reader(io.StringIO(p.stdout)))[1:]), p.stderr[-200:]
bad = refused = empty = large = 0; queries = [query() for _ in range(N)]
with ThreadPoolExecutor(3) as pool:
    for q, (code, got, err) in zip(queries, pool.map(ours, queries)):
        try: want = norm(db.execute(q).fetchall())
        except duckdb.Error as e: refused += 1; print('refused', str(e)[:200], q.replace(T, 'T')) if '-v' in sys.argv else None; continue
        empty += not want
        # Which rows a LIMIT keeps is open.
        if len(want) == 5000: large += 1; want, got = [5000], [len(got)]
        if code or got != want: bad += 1; print('BAD', q.replace(T, 'T'), err if code else '', len(got), len(want), [x for x in zip(got, want) if x[0] != x[1]][:1], flush=True)
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB, {empty} without rows, {large} too large to compare')
sys.exit(bad > 0)
