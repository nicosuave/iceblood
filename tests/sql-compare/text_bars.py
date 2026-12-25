# text_bars.py BIN SEED N: random ORDER BY text LIMIT n, MIN and MAX of text against DuckDB where many files, row groups and pages
# start with the same string, so that which of them may be left out is about ties. Few or many strings, nulls, filters, offsets,
# a second key, joins and unions. One query in eight reads long URLs that nearly all differ, with little memory, so that workers drop
# the strings of earlier row groups and number later ones anew.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-bars-'); db = duckdb.connect()
tables = []
for k in range(6):
    m, values = R.randrange(1, 9999, 2), C([1, 2, 5, 40, 3000])
    code = C([f'((i * {m}) % {values})', f'(i // {C([700, 5000, 40000])})', f'least(i * {m} % 77, i * 31 % 50)'])
    text = C([f'{code}::VARCHAR', f"'https://a.b/' || {code}", f"strftime(DATE '2026-01-01' + ({code} % 900)::INT, '%Y-%m-%d')", f"CASE WHEN {code} % 5 = 0 THEN '' ELSE repeat('é', ({code} % 9)::INT) || {code} END"])
    if C([0, 1]): text = f'CASE WHEN i % {C([2, 13, 9000])} = 0 THEN NULL ELSE {text} END'
    os.mkdir(f'{T}/t{k}')
    for f in range(C([1, 3, 12])):
        n = C([100, 9000, 60000])
        db.execute(f"COPY (SELECT i, i % 50 g, {text} s FROM range({f * 50000}, {f * 50000 + n}) t(i)) TO '{T}/t{k}/{f}.parquet' (ROW_GROUP_SIZE {C([2048, 10000, 122880])}{C(['', ', DICTIONARY_SIZE_LIMIT 1'])})")
    tables.append(f"'{T}/t{k}/*.parquet'")
os.mkdir(f'{T}/urls')
db.execute(f"COPY (SELECT i, i % 50 g, 'https://a.b/' || lpad((hash(i // 3) % 100000000)::VARCHAR, 9, '0') || repeat('x', 40) s FROM range(1200000) t(i)) TO '{T}/urls/0.parquet' (ROW_GROUP_SIZE {C([60000, 122880])}, DICTIONARY_SIZE_LIMIT 200000)")
def query(t):
    where = C(['', '', '', f'WHERE i % {C([2, 500])} = 1', "WHERE s > '2'", 'WHERE g < 7'])
    if R.random() < .3: return f"SELECT {C(['min', 'max'])}(s){C(['', '', ' FILTER (WHERE g = 3)'])} FROM {t} {where}"
    way = f"{C(['', ' DESC'])} NULLS {C(['FIRST', 'LAST'])}"
    limit = f"LIMIT {C([1, 2, 10, 100, 5000])}{C(['', '', f' OFFSET {R.randrange(300)}'])}"
    kind = R.randrange(4)
    if kind == 0: return f'SELECT s, i, g FROM {t} {where} ORDER BY s{way}, i{C(["", " DESC"])} {limit}'
    if kind == 1: return f'SELECT s FROM (SELECT * FROM {t} UNION ALL SELECT * FROM {C(tables)}) {where} ORDER BY s{way} {limit}'
    if kind == 2: return f'SELECT s, w FROM {t} JOIN (SELECT range g, range % 3 w FROM range(40)) USING (g) {where} ORDER BY s{way}, w {limit}'
    return f'SELECT s FROM {t} {where} ORDER BY s{way} {limit}'
bad = 0
for _ in range(N):
    many = R.random() < .125
    q = query(f"'{T}/urls/*.parquet'" if many else C(tables))
    how = ['--no-init', '--workers', C(['1', '2']), '--memory', '200'] if many else []
    want = [['NULL' if v is None else str(v) for v in r] for r in db.execute(q).fetchall()]
    p = subprocess.run([BIN, *how, q], capture_output=True, text=True, timeout=120)
    got = list(csv.reader(io.StringIO(p.stdout)))[1:]
    got = [r or [''] for r in got if not (r and r[0].startswith('time_us='))]
    if p.returncode or got != want:
        bad += 1; print('BAD', how, q, p.stderr[:300], got[:3], want[:3], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad')
