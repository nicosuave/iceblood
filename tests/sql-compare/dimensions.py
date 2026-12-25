# dimensions.py BIN SEED N: joins of a table with several small ones, in Parquet files, against DuckDB. Fails too when hardly any plan
# reads small inputs together.
import csv, io, os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
tmp = tempfile.TemporaryDirectory()
os.chdir(tmp.name)
DIMS = 'abcd'
SIZES = {'a': 40, 'b': 300, 'c': 7, 'd': 2000}
db.execute(f"select setseed({(seed % 100) / 100})")
db.execute("copy (select i id, " + ', '.join(f"case when random() < 0.05 then null else (random() * {SIZES[k] * 1.1})::int end {k}" for k in DIMS)
           + ", (random() * 100)::int v from range(60000) r(i)) to 'f.parquet' (row_group_size 20000)")
for k in DIMS:
    # Some keys come twice.
    db.execute(f"copy (select case when i % 11 = 10 then i - 1 else i end id, i % 5 x, case when i % 9 = 0 then null else i % 40 end y, 't' || i % 6 t"
               f" from range({SIZES[k]}) r(i)) to '{k}.parquet'")


def where(n):
    return R.choice([f'{n}.x = {R.randrange(6)}', f'{n}.y < {R.randrange(40)}', f"{n}.t in ('t1', 't{R.randrange(8)}')", f'{n}.id < {R.randrange(1, 50)}', f'{n}.x <> 2', f'{n}.y is null', 'true'])


def query():
    dims = R.sample(DIMS, R.choice([2, 2, 3, 3, 4]))
    if R.random() < 0.15: dims.append(R.choice(dims))
    names = [f'{k}{i}' for i, k in enumerate(dims)]
    text, conds, shown = "'f.parquet' f", [], ['f.id', 'f.v']
    for i, (n, k) in enumerate(zip(names, dims)):
        on = f'f.{k} = {n}.id'
        if i and R.random() < 0.15: on = f'{names[0]}.y = {n}.id' if R.random() < 0.5 else on + f' and {names[0]}.x {R.choice(["=", "<", "<>"])} {n}.x'
        kind = R.choices(['join', 'left join', 'exists', 'not exists', 'in', 'not in'], [12, 3, 1, 3, 1, 2])[0] if i else 'join'
        if kind in ('exists', 'not exists'): conds.append(f"{kind} (select 1 from '{k}.parquet' {n} where {on} and {where(n)})"); continue
        if kind in ('in', 'not in'): conds.append(f"f.{k} {kind} (select {n}.id from '{k}.parquet' {n} where {where(n)})"); continue
        text += f" {kind} '{k}.parquet' {n} on {on}"
        shown += [f'{n}.x', f'{n}.t']
        conds.append(where(n))
    if R.random() < 0.3: conds.append(f'f.v < {R.randrange(100)}')
    q = f"from {text} where {' and '.join(conds)}"
    if R.random() < 0.5: return f"select {', '.join(shown[2:4])}, count(*) n, sum(f.v) s, min(f.id) m {q} group by all"
    return f"select count(*), {', '.join(f'count({c})' for c in shown)}, sum(f.id), sum(f.v) {q}"


bad = together = 0
for n in range(N):
    q = query()
    want = sorted(['NULL' if v is None else str(v) for v in r] for r in db.execute(q).fetchall())
    p = subprocess.run([BIN, q], capture_output=True, text=True, timeout=120)
    got = sorted([v or 'NULL' for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:])
    if p.returncode or got != want:
        bad += 1
        print('BAD', q, p.stderr[-300:], len(got), len(want), got[:3], want[:3], flush=True)
    together += ' side by side: ' in subprocess.run([BIN, 'explain analyze ' + q], capture_output=True, text=True).stdout
print(f'{N} queries, {bad} differ, {together} read small inputs together')
sys.exit(bad > 0 or together < N // 5)
