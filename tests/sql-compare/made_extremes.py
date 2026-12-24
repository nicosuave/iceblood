# made_extremes.py BIN SEED N: MIN, MAX, ARG_MIN and ARG_MAX of texts that functions make, against DuckDB, for one group, up to 64 and
# many, over columns whose texts repeat, are new in each row group or stored without a dictionary, also over joins and unions, with one
# worker and with 4 MB of memory. Beside them the same texts are counted, grouped by or listed, which need their numbers for longer.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-extremes-'); db = duckdb.connect()
tables = []
for k in range(6):
    n, m = C([50, 5000, 60000, 200000]), R.randrange(1, 9999, 2)
    def text():
        code = C([f'((i * {m}) % {C([1, 5, 40, 3000])})', f'(i // {C([1, 9, 700])})', '(i * 7919 % 100003)', f'(i // {C([20000, 40000])} * 1000 + i % 300)'])
        s = C([f'{code}::VARCHAR', f"'https://a.b/' || {code}", f"CASE WHEN {code} % 5 = 0 THEN '' ELSE repeat('é', ({code} % 9)::INT) || {code} END", f"md5({code}::VARCHAR)"])
        return f'CASE WHEN i % {C([2, 13, 9000])} = 0 THEN NULL ELSE {s} END' if R.random() < .4 else s
    db.execute(f"COPY (SELECT i, i % 7 g, i % 64 h, i % 65 j, i * {m} % 20011 u, (i * 31) % 1009 o, {text()} s, {text()} t FROM range({n}) x(i)) TO '{T}/{k}.parquet' (ROW_GROUP_SIZE {C([2048, 20000, 122880])}{C(['', ', DICTIONARY_SIZE_LIMIT 1'])})")
    tables.append(f"'{T}/{k}.parquet'")
def made():
    a, b = C(['s', 't']), C(['s', 't'])
    return C([f"{a} || 'x'", f'upper({a})', f'reverse({a})', f'substr({a}, {C([2, 9, 14])})', f'{a} || {b}', f"g || '-' || {a}", "'n' || i", "'k' || o", f'coalesce({a}, {b})', f"coalesce(upper({a}), 'q' || u)",
              f"CASE WHEN g < 3 THEN {a} ELSE upper({b}) END", f"replace({a}, '1', '')", f"concat({a}, {b})", f"nullif({a} || '', '5')", f"string_split({a}, '/')", f"lower(upper({a}))", a])
def aggregate(x):
    f = C(['', '', '', f" FILTER (WHERE {C(['g = 3', 'i % 1000 = 5', 's IS NOT NULL', 'i < 0'])})"])
    return C([f'min({x})', f'max({x})', f'min({x})', f'max({x})', f'arg_min({x}, i)', f'arg_max({x}, i)', f'max({made()})', f'count({x})', f'count(DISTINCT {x})', f'max(length({x}::VARCHAR))', 'count(*)', 'sum(i)']) + f
def query():
    x, t = made(), C(tables)
    aggs = ', '.join([f'{C(["min", "max"])}({x})'] + [aggregate(x if R.random() < .6 else made()) for _ in range(R.randrange(3))])
    where = C(['', '', f'WHERE i % {C([2, 500])} = 1', 'WHERE g < 4', "WHERE s > '2'"])
    source = C([t, t, t, f'(SELECT * FROM {t} UNION ALL SELECT * REPLACE (i + 1000000 AS i) FROM {C(tables)})', f'{t} JOIN (SELECT range g, range % 3 w FROM range(5)) USING (g)', f'(SELECT * REPLACE (s || chr(97) AS s) FROM {t})'])
    keys = C(['', '', 'g', 'h', 'j', 'u', 'g, o', f'{made()}'])
    if not keys: return f'SELECT {aggs} FROM {source} {where}'
    if R.random() < .1: return f'SELECT {keys}, {aggs} FROM {source} {where} GROUP BY ROLLUP ({keys})'
    return f'SELECT {keys}, {aggs} FROM {source} {where} GROUP BY {keys}'
bad = skipped = 0
for _ in range(N):
    q = query()
    try: want = sorted(['NULL' if v is None else v for v in r] or [''] for r in db.execute(f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z').fetchall())
    except duckdb.Error: skipped += 1; continue
    flags = C([[], [], ['--workers', '1'], ['--memory', '4'], ['--workers', '2', '--memory', '4']])
    p = subprocess.run([BIN, *flags, q], capture_output=True, text=True, timeout=120)
    got = sorted(r or [''] for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (r and r[0].startswith('time_us=')))
    if p.returncode and '--memory' in p.stderr: skipped += 1; continue
    if p.returncode or got != want:
        bad += 1; print('BAD', *flags, q, p.stderr[:300], [(a, b) for a, b in zip(got, want) if a != b][:2], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {skipped} skipped')
