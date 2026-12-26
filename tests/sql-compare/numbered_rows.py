# numbered_rows.py BIN SEED N: row_number() OVER (PARTITION BY .. ORDER BY ..) of which only the partition's columns are read, the order then
# being dropped, beside queries that do tell the order: other columns, texts equal by a collation, sort keys above. The
# order is always by a unique column, so there is one answer. Against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-numbered-'); db = duckdb.connect(); db.execute('SET threads = 1')
for k, n in enumerate([0, 500, 30_000]):
    db.execute(f"""COPY (SELECT n i, hash(n) % 1000003 * 100000 + n j, CASE WHEN n % 11 <> 3 THEN hash(n, 1) % {n // 6 + 1} END k, CASE WHEN n % 13 <> 3 THEN 'g' || hash(n, 2) % 40 END g,
        CASE WHEN hash(n, 3) % 4 = 0 THEN 'NaN'::DOUBLE ELSE (hash(n, 3) % 4 / 2)::DOUBLE END d, (hash(n, 4) % 9000 / 4)::DECIMAL(9, 2) m, CASE WHEN n % 2 = 0 THEN 'Ab' ELSE 'aB' END || hash(n, 5) % 9 t
        FROM range({n}) r(n)) TO '{T}/t{k}.parquet'""")
KEYS = [['k'], ['k'], ['g'], ['k', 'g'], ['d'], ['g', 'd'], ['k', 'm'], ['i'], ['t'], ['m % 7']]
def query():
    t = f"(SELECT *, t COLLATE NOCASE c FROM '{T}/t{C([0, 1, 2, 2])}.parquet'{C(['', '', ' WHERE m > 900', ' WHERE i % 3 = 1'])})"
    by = C(KEYS + [['c'], ['c', 'g']]); order = C(['i', 'j', 'j DESC', 'i DESC', 'm, i', 'd DESC, j'])
    part = C([f'PARTITION BY {", ".join(by)} '] * 9 + ['']); r = f'row_number() OVER ({part}ORDER BY {order})'
    read = C([by, by, by, by[:1], by + ['r'], ['r'], by + ['j'], ['t'], ['i']]); read = [{'c': 'ascii(c::VARCHAR)', 'd': 'd::VARCHAR'}.get(x, x) for x in read]
    cut = C(['r = 1', 'r = 1', 'r = 1', 'r <= 3', 'r = 2', 'r > 1', 'r % 2 = 1']) + C(['', '', '', ' AND m > 1000', ' AND k > 5']); rows = f'(SELECT *, {r} r FROM {t}) y WHERE {cut}'; p = R.random()
    if p < .25: return f'SELECT {", ".join(f"{x} c{i}" for i, x in enumerate(read))} FROM {rows}'
    if p < .45: return f'SELECT {read[0]} x, count(*), min({C(read)}) FROM {rows} GROUP BY 1'
    if p < .6: return f'SELECT count(*), count(DISTINCT {C(read)}), max({C(["r", "r", "m", "k"])}) FROM {rows}'
    if p < .7: return f'SELECT {read[0]} x FROM {rows} ORDER BY {C(["r", "k", "j"])} NULLS LAST, {read[0]} NULLS LAST, j LIMIT {C([1, 20])}'
    if p < .85: return f'SELECT u.i, y.r FROM (SELECT {", ".join(dict.fromkeys(by[:1] + ["j"]))}, {r} r FROM {t}) y JOIN (SELECT i, j FROM {t}) u ON u.j = y.j WHERE {C(["r = 1", "r < 3"])}'
    return f'SELECT count(*) FROM (SELECT DISTINCT ON ({", ".join(by)}) {C(["*", by[0], "j"])} FROM {t} ORDER BY {", ".join(by)}, {order})'
bad = refused = 0
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
    try: want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; print('refused', str(e)[:200], q.replace(T, 'T')) if '-v' in sys.argv else None; continue
    p = subprocess.run([BIN, '--workers', C('14'), q], capture_output=True, text=True, timeout=300)
    got = sorted(g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    if p.returncode or got != want:
        bad += 1; print('BAD', q.replace(T, 'T'), p.stderr[:300], [x for x in zip(got, want) if x[0] != x[1]][:2], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
sys.exit(bad > 0)
