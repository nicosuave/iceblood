# wide_limits.py BIN SEED N: ORDER BY with a LIMIT over 100,000 to 400,000 rows by UBIGINT, HUGEINT, UUID and DECIMAL(38, s) keys and hashes, up and
# down, with nulls first and last, ties, further keys, OFFSET and filters, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-limits-'); db = duckdb.connect()
for k, (n, at) in enumerate([(100_000, 'n'), (400_000, 'n * 7919 % 1000003'), (250_000, '250000 - n')]):
    db.execute(f"""COPY (SELECT n i, CASE WHEN n % 90000 <> 7 THEN hash(n) END u, CASE WHEN n % 5 <> 2 THEN ({at})::HUGEINT * 100000000000000 - 5000000000000000000 END h, ({at})::UBIGINT * 17000000000000 w,
        CASE WHEN n % 11 <> 2 THEN (({at}) % 5000)::DECIMAL(38, 2) * 1000000000000000000000 - 9 END m, md5((n % 60000)::VARCHAR)::UUID g, (n % 1000)::BIGINT s FROM range({n}) r(n)) TO '{T}/t{k}.parquet'""")
def query():
    k = C(['u', 'u', 'h', 'w', 'm', 'g', 'hash(i)', 'hash(s)', 'h - 1', '-m', 'i']); down = C(['', ' DESC']) + C(['', '', ' NULLS FIRST', ' NULLS LAST'])
    limit = C([1, 3, 10, 100, 1000, 5000]); skip = C(['', '', '', ' OFFSET 7', ' OFFSET 900']); where = C(['', '', '', ' WHERE s < 400', ' WHERE i % 3 = 0', ' WHERE u IS NULL'])
    t = f"'{T}/t{C([0, 1, 2])}.parquet'"
    if R.random() < .3: return f'SELECT {k} v FROM {t}{where} ORDER BY {k}{down} LIMIT {limit}{skip}'
    return f'SELECT i, {k} v FROM {t}{where} ORDER BY {k}{down}, {C(["i", "i DESC", "s, i", "s DESC, i"])} LIMIT {limit}{skip}'
bad = 0
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
    want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(q).fetchall())
    p = subprocess.run([BIN, *C([[], [], ['--workers', '1'], ['--memory', '60']]), '--mode', 'csv', q], capture_output=True, text=True, timeout=300)
    got = sorted(g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:])
    if p.returncode or got != want: bad += 1; print('BAD', q, p.stderr[:300], [(g, w) for g, w in zip(got, want) if g != w][:2], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
