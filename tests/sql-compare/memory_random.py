"""memory_random.py BIN SEED N: wide results that are collected, sorted, joined back and grouped into lists with 2 to 16 workers and --memory from too little to
plenty, against DuckDB: strings of any length, nested values, NULLs, numbers past 64 bits, one to forty columns. Too little memory may be an error that
says so, never another answer or a crash."""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
csv.field_size_limit(1 << 30)
R = random.Random(SEED); C = R.choice; db = duckdb.connect(config={'memory_limit': '4GB', 'threads': 3})
T = tempfile.TemporaryDirectory(prefix='memory-random-')
ROWS = C([60000, 250000])
wide = ', '.join(f'(hash(i, {k}) % {C([3, 1000, 10**12])})::BIGINT n{k}' for k in range(25))
db.execute(f"""COPY (SELECT i, (hash(i, 100) % {ROWS // 3})::INT k, CASE WHEN i % 9 > 0 THEN md5(i::VARCHAR) END s, 'c' || hash(i, 101) % 50 c, repeat('ab', (hash(i, 102) % 60)::INT) t, (i::HUGEINT * 10000000000000000000000)::DECIMAL(38, 0) h,
  CASE WHEN i % 7 > 0 THEN [i, NULL, i % 4] END l, {{'a': i % 5, 'b': 'z' || i % 77}} st, i / 8.0 x, i % 3 = 0 b, DATE '2020-01-01' + (i % 900)::INT d, {wide} FROM range({ROWS}) r(i)) TO '{T.name}/t.parquet' (ROW_GROUP_SIZE {C([2048, 30000])})""")
COLS = ['k', 's', 'c', 't', 'h', 'l', 'st', 'x', 'b', 'd'] + [f'n{k}' for k in range(25)]
A = f"'{T.name}/t.parquet'"
def some(n): return R.sample(COLS, min(n, len(COLS)))

def query():
    cs = some(C([1, 2, 3, 4, 8, 20, 35])); c = ', '.join(cs); m = C([2, 5, 40])
    flat = [x for x in cs if x not in ('l', 'st')] or ['k']; f = C(flat)
    return C([
        lambda: f'SELECT i, {c} FROM {A} ORDER BY {f}, i LIMIT {C([10, 5000, ROWS])} OFFSET {C([0, 100, ROWS // 2])}',
        lambda: f'WITH w AS MATERIALIZED (SELECT i, {c} FROM {A} WHERE i % {m} <> 0) SELECT p.*, q.i FROM w p JOIN w q ON p.i = q.i + {C([1, 1000])}',
        lambda: f'WITH w AS MATERIALIZED (SELECT i, {c} FROM {A}) SELECT count(*), max(i), count(DISTINCT {f}) FROM w UNION ALL SELECT i, i, i FROM w WHERE i % 997 = 0',
        lambda: f'SELECT i, {c}, row_number() OVER (PARTITION BY n1 % 50 ORDER BY {f}, i) rn, sum(k) OVER (PARTITION BY c) FROM {A}',
        lambda: f'SELECT k % {C([10, 5000])} g, list_sort(list({f})), max(t), count(*) FROM {A} GROUP BY g',
        lambda: f'SELECT k, arg_max({cs[0]}, i), arg_min({cs[-1]}, i), sum(n2) FROM {A} GROUP BY k',
        lambda: f'SELECT a.i, {", ".join("a." + x for x in cs)}, z.s zs, z.l zl FROM {A} a {C(["", "LEFT ", "FULL "])}JOIN (SELECT * FROM {A} WHERE i % {m} = 0) z ON a.k = z.i',
        lambda: f'SELECT DISTINCT {", ".join(flat)} FROM {A}',
        lambda: f'SELECT i, {c} FROM {A} WHERE k IN (SELECT n0 FROM {A}) UNION ALL SELECT i, {c} FROM {A} WHERE b'])()

bad = small = refused = 0
def norm(v):
    return 'NULL' if v is None or v == 'NULL' else v.lower() if v in ('True', 'False') else v
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
    try: want = sorted([norm(v) for v in x] for x in db.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; print(str(e)[:200]) if refused < 3 else 0; continue
    how = ['--workers', C(['2', '4', '16']), '--memory', C(['1', '5', '20', '50', '100', '200', '500', '1500'])]
    r = subprocess.run([BIN, '--no-init', *how, q], capture_output=True, text=True, timeout=120)
    if r.returncode == 1 and 'memory' in r.stderr: small += 1; print('too little', how, q[:300], r.stderr[:150]) if int(how[3]) >= 100 else 0; continue
    got = sorted([norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]) if not r.returncode else r.stderr[-300:]
    if got != want: bad += 1; print('BAD', how, q, r.returncode, got if r.returncode else [(x, y) for x, y in zip(got, want) if x != y][:1], len(got), len(want), flush=True)
print(f'{SEED}: {N} queries, {bad} bad, {small} with too little memory, {refused} refused by DuckDB'); sys.exit(bad > 0)
