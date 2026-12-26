# whole_quantiles.py BIN SEED N: random quantiles over all rows against DuckDB: numbers, dates, moments and decimals that are sorted,
# skewed, repeated or null, with NaN and infinities, several shares, FILTER, WITHIN GROUP, other aggregates beside them, and expressions. Some run with 4 MB of memory, so that the rows go to disk.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-quantiles-'); db = duckdb.connect()
tables = []
for k in range(5):
    n = [0, 1, 700, 80000, 300000][k]
    v = lambda: C(['i', '-i', '(i * 7919) % 100003', 'i % 3', '(i * 31 % 1000) ** 3', 'CASE WHEN i % 100 < 97 THEN 5 ELSE i END', 'least(i, 9)', '(i * 7919) % 5 + i // 1000', '42'])
    null = lambda e: f'CASE WHEN i % {C([2, 17])} = 0 THEN NULL ELSE {e} END' if C([0, 0, 1]) else e
    real = C(["{} / 7.0", "CASE WHEN i % 50 = 0 THEN 'nan'::DOUBLE WHEN i % 50 = 1 THEN 'inf'::DOUBLE WHEN i % 50 = 2 THEN '-inf'::DOUBLE WHEN i % 50 = 3 THEN -0.0 ELSE {} / 3.0 END"])
    cols = [f'{null(v())}::BIGINT a', f'{null(real.format(v()))}::DOUBLE b', f"{null(f'(DATE {chr(39)}2020-01-01{chr(39)} + ({v()} % 9000)::INT)')}::DATE c", f'{null(f"make_timestamp(({v()} * 1000003)::BIGINT)")} d',
            f'(({null(v())}) % 1000000)::DECIMAL(12,3) e', f'{null(f"{v()} % 30000")}::SMALLINT f', f'({null(v())} % 1000)::FLOAT g']
    db.execute(f"COPY (SELECT i, i % 7 k, {', '.join(cols)} FROM range({n}) t(i)) TO '{T}/t{k}.parquet' (ROW_GROUP_SIZE {C([10000, 122880])})")
    tables.append(f"'{T}/t{k}.parquet'")
def share(): return C(['0.5', '0', '1', '0.25', '0.9', '0.99', '0.999', '0.0001', str(round(R.random(), 3))])
def one():
    c = C('abcdefg'); only = C(['', '', f' FILTER (WHERE k {C(["= 3", "< 5", "> 9"])})', ' FILTER (WHERE a > 5)'])
    some = lambda: '[' + ', '.join(share() for _ in range(C([1, 2, 5, 20]))) + ']'
    return C([f'median({c})', f'mad({c})', f'mad({c})', f'quantile_cont({c}, {share()})', f'quantile_disc({c}, {share()})', f'quantile_cont({c}, {some()})', f'quantile_disc({c}, {some()})',
              f"percentile_cont({share()}) WITHIN GROUP (ORDER BY {c}{C(['', ' DESC'])})", f"percentile_disc({share()}) WITHIN GROUP (ORDER BY {c}{C(['', ' DESC'])})"]) + only
def query():
    t = C(tables + tables[3:]); where = C(['', '', 'WHERE i % 3 = 1', 'WHERE a > 100', 'WHERE false'])
    items = [one() for _ in range(C([1, 1, 2, 4]))] + C([[], [], ['count(*)', 'max(d)'], ['sum(a)'], ['count(DISTINCT f)']])
    if C([0, 0, 0, 1]): items.append(f'quantile_cont(a, {share()}) - 2 * min(a)')
    if C([0, 0, 0, 0, 1]): return f'SELECT x + 1 FROM (SELECT median(a) x, count(*) n FROM {t} {where}) WHERE n > 5'
    return f'SELECT {", ".join(items)} FROM {t} {where}'
def same(x, y):
    if x == y: return True
    if x[:1] == '[' and y[:1] == '[':
        p, q = x[1:-1].split(', '), y[1:-1].split(', ')
        return len(p) == len(q) and all(map(same, p, q))
    try: return x.lower() == y.lower() or abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y)))
    except ValueError: return False
bad = refused = 0
for _ in range(N):
    q = query()
    try:
        r = db.execute(q); names = [d[0] for d in r.description]; r.fetchall()
        want = [['NULL' if v is None else v for v in w] for w in db.execute(f"SELECT {', '.join(f'c{i}::VARCHAR' for i in range(len(names)))} FROM ({q}) t({', '.join(f'c{i}' for i in range(len(names)))})").fetchall()]
    except duckdb.Error: refused += 1; continue
    p = subprocess.run([BIN, *C([[], [], ['--memory', '4']]), q], capture_output=True, text=True, timeout=120)
    got = [g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:]]
    if p.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q, p.stderr[:300], [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:3], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
