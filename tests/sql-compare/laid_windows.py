# laid_windows.py BIN SEED N: windows over narrow rows that an earlier window has put in order, against DuckDB: the same partitions, some of the
# earlier order's columns among them, and orders that are or aren't the start of the earlier one, with nulls, doubles of either zero and texts.
import os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; db = duckdb.connect(config={'threads': 2})
T = tempfile.TemporaryDirectory(prefix='iceblood-laid-')
COLS = ['p', 't', 'x', 'd']
paths = []
for k, n in enumerate([900, 70000, 150000]):
    paths.append(f'{T.name}/t{k}.parquet')
    db.execute(f"""COPY (SELECT i, (hash(i, {seed}) % {C([7, 900, 40000])})::INT p, CASE WHEN hash(i, 1) % 9 > 0 THEN 'some/start/' || hash(i, 2) % {C([5, 3000])} END t,
        CASE WHEN hash(i, 3) % 7 > 0 THEN (hash(i, 4) % 12)::INT - 6 END x, CASE hash(i, 5) % 6 WHEN 0 THEN -0.0::DOUBLE WHEN 1 THEN 0.0::DOUBLE WHEN 2 THEN 'nan'::DOUBLE WHEN 3 THEN NULL ELSE (hash(i, 6) % 9)::DOUBLE END d
        FROM range({n}) r(i)) TO '{paths[-1]}' (ROW_GROUP_SIZE 20000)""")

def key(c): return f"{c} {C(['', '', 'DESC'])} {C(['', '', 'NULLS FIRST', 'NULLS LAST'])}"
def over(by, order): return 'PARTITION BY ' + ', '.join(by) + (' ORDER BY ' + ', '.join(order) if order else '')
def call(w, ordered):
    return C(['sum(i)', 'count(*)', 'min(t)', 'max(x)', 'count(DISTINCT x)' if not ordered else 'rank()', 'count(DISTINCT t)' if not ordered else 'dense_rank()', 'count(d)']) + f' OVER ({w})'

bad = 0
for q in range(N):
    by = R.sample(COLS, C([1, 1, 2])); rest = [c for c in COLS if c not in by]
    order = [key(c) for c in R.sample(rest, C([1, 2, len(rest)]))]
    names = [o.split()[0] for o in order]
    sql, made = f"SELECT i, p, t, x, d FROM '{C(paths[1:] * 3 + paths[:1])}'", []
    for level in range(C([2, 2, 3])):
        if level == 0: w, o = over(by, order), order
        else:
            j = R.randrange(len(order) + 1)
            b, o = by + names[:j], order[j:][:R.randrange(3)]
            R.shuffle(b)
            if R.random() < .25: o = [key(names[-1])]
            if R.random() < .1: b = b[1:] or b
            w = over(b, o)
        calls = [f'{call(w, bool(o))} c{level}{k}' for k in range(C([1, 2, 3]))]
        sql = f"SELECT *, {', '.join(calls)} FROM ({sql})"
        made += [f'c{level}{k}' for k in range(len(calls))]
    # Sums of a hash of each row need no order. Row numbers of peers differ, so no call gives any.
    keep = ['i'] + R.sample(made, C([1, len(made)]))
    out = f"SELECT count(*), {', '.join(f'count({c}), min({c}), max({c}), count(DISTINCT {c})' for c in keep)}, {', '.join(f'sum(i * (length({c}::VARCHAR) + 1))' for c in keep)} FROM ({sql})"
    want = db.execute(f"COPY ({out}) TO '{T.name}/want.csv' (HEADER false)") and open(f'{T.name}/want.csv').read()
    got = subprocess.run([BIN, '--no-init', '--mode', 'csv', '--workers', str(C([1, 2, 4])), out], capture_output=True, text=True, timeout=120)
    text = '\n'.join(got.stdout.splitlines()[1:2]) + '\n'
    if text != want:
        bad += 1
        print(f'--- {q}\n{out}\niceblood {text or got.stderr[:500]}\nduckdb   {want}')
print(f'{seed}: {N} queries, {bad} bad')
