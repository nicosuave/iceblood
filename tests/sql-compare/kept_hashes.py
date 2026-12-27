# kept_hashes.py BIN SEED N: joins and filters on md5, sha1 and sha256 of numbers, dates and moments that repeat in runs, at random or not at
# all, with nulls, casts that fail and texts around them. Against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-kept-hashes-'); db = duckdb.connect()
db.execute(f"""COPY (SELECT n id, (n // 9 % 7000)::INTEGER runs, CASE WHEN n % 5 <> 2 THEN (hash(n) % 40000)::BIGINT * 1048576 END far, (hash(n, 1) % 300)::INTEGER - 150 few, DATE '2026-01-01' + (hash(n, 2) % 900)::INTEGER d,
    ((hash(n, 3) % 5000)::INTEGER / 4)::DECIMAL(9, 2) m, TIMESTAMP '2026-01-01' + INTERVAL (n // 50) SECOND ts, CASE WHEN n % 1000 = 7 THEN -9223372036854775808 ELSE n // 3 END low, 'u' || n % 10 t FROM range(300000) r(n)) TO '{T}/a.parquet'""")
db.execute(f"COPY (SELECT * REPLACE (CASE WHEN id % 11 <> 3 THEN runs END AS runs) FROM '{T}/a.parquet' WHERE hash(id, 9) % 40 = 0) TO '{T}/b.parquet'")
def text(c):
    s = C(['{}::VARCHAR'] * 4 + ["'user-' || {}::VARCHAR", "upper({}::VARCHAR || 'x')", "{}::VARCHAR || {}::VARCHAR"]).format(*[c] * 2)
    return f"{C(['md5', 'md5', 'sha256', 'sha1'])}({s})"
def query():
    c = C(['runs', 'far', 'few', 'd', 'm', 'ts', 'low', 'id']); h = text('@'); a, b = h.replace('@', 'a.' + c), h.replace('@', 'b.' + c); p = R.random()
    more = C(['', '', ' AND a.few < 100', ' AND a.t = b.t', f" AND md5(a.{c}::VARCHAR) < 'c'"])
    low = f"{h.replace('@', C(['runs', 'far', 'few', 'low', 'd']))} {C(['<', '>=', '<>'])} '{C('27ad')}'"
    if p < .4: return f"SELECT count(*), sum(a.id), sum(b.id) FROM '{T}/a.parquet' a {C(['', 'LEFT ', 'RIGHT ', 'FULL '])}JOIN '{T}/b.parquet' b ON {a} = {b}{more}"
    if p < .55: return f"SELECT count(*), sum(id) FROM '{T}/a.parquet' a WHERE {C(['', 'NOT '])}EXISTS (FROM '{T}/b.parquet' b WHERE {a} = {b})"
    if p < .65: return f"SELECT count(*), sum(id) FROM '{T}/a.parquet' a WHERE {a} {C(['', 'NOT '])}IN (SELECT {b} FROM '{T}/b.parquet' b{C(['', f' WHERE b.{c} IS NOT NULL'])})"
    if p < .85: return f"SELECT count(*), sum(id), min({h.replace('@', c)}) FROM '{T}/a.parquet' WHERE {low}{C(['', ' AND few > 0', ' OR few = 3'])}"
    return f"SELECT t, count(*), max(k) FROM (SELECT t, {h.replace('@', c)} k FROM '{T}/a.parquet' WHERE id % 3 = 0) JOIN (SELECT DISTINCT {b} k FROM '{T}/b.parquet' b) USING (k) GROUP BY t"
bad = refused = 0
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
    try: want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; print('refused', str(e)[:200], q.replace(T, 'T')) if '-v' in sys.argv else None; continue
    p = subprocess.run([BIN, '--workers', C('14'), q], capture_output=True, text=True, timeout=300)
    got = sorted(g for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if g and not g[0].startswith('time_us='))
    if p.returncode or got != want: bad += 1; print('BAD', q.replace(T, 'T'), p.stderr[:300], got[:2], want[:2])
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
sys.exit(bad > 0)
