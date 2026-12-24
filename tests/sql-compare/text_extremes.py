# text_extremes.py BIN SEED N: random MIN and MAX of strings against DuckDB, with and without groups, filters, FILTER clauses,
# DISTINCT, joins and unions. Strings come from dictionary and plain pages, share prefixes, and are empty, null or not ASCII.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-texts-'); db = duckdb.connect()
tables = []
for k in range(6):
    n, m, values = C([0, 1, 5000, 30000, 90000]), R.randrange(1, 9999, 2), C([1, 3, 200, 7000, 10 ** 6])
    code = f'((i * {m}) % {values})'
    text = C([f'{code}::VARCHAR', f"'prefix-' || {code}", f"'same-long-prefix-' || lpad({code}::VARCHAR, 9, '0')", f"CASE WHEN {code} % 5 = 0 THEN '' WHEN {code} % 5 = 1 THEN 'é' || {code} WHEN {code} % 5 = 2 THEN chr(({code} % 90 + 33)::INT) ELSE '日本' || {code} END"])
    if C([0, 1]): text = f'CASE WHEN i % {C([1, 2, 13])} = 0 THEN NULL ELSE {text} END'
    path = f'{T}/t{k}.parquet'
    db.execute(f"COPY (SELECT i, i % {C([1, 7, 3000])} g, {text} s, reverse({text}) z FROM range({n}) t(i)) TO '{path}' (ROW_GROUP_SIZE {C([2048, 20000, 122880])}{C(['', ', DICTIONARY_SIZE_LIMIT 1'])})")
    tables.append(f"'{path}'")
def query():
    t = C(tables)
    s = lambda: C(['s', 's', 'z', "s || 'x'", 'upper(s)', 'left(z, 2)', "coalesce(s, 'none')"])
    agg = lambda: f"{C(['min', 'max'])}({C(['', '', '', 'DISTINCT '])}{s()}){C(['', '', '', f' FILTER (WHERE i % {C([2, 1000])} = 0)', ' FILTER (WHERE false)'])}"
    aggs = ', '.join([agg() for _ in range(R.randrange(1, 4))] + C([[], ['count(s)'], ['count(*)', 'max(i)'], ['any_value(g)'][:0]]))
    source = C([t, t, t, f'(SELECT * FROM {t} UNION ALL SELECT * FROM {C(tables)})', f'(SELECT a.i, a.g, b.s, a.z FROM {t} a JOIN {C(tables)} b ON a.i = b.i)', f'(SELECT i, g, max(s) s, min(z) z FROM {t} GROUP BY i, g)'])
    where = C(['', '', f'WHERE i % {C([2, 500])} = 1', "WHERE s > '5'", 'WHERE false'])
    if C([0, 1]): return f'SELECT {aggs} FROM {source} t {where}'
    return f'SELECT g, {aggs} FROM {source} t {where} GROUP BY g ORDER BY g'
bad = 0
for _ in range(N):
    q, opts = query(), C([[], [], ['--workers', '1'], ['--memory', '1']])
    want = [['NULL' if v is None else str(v) for v in x] for x in db.execute(q).fetchall()]
    r = subprocess.run([BIN, '--no-init', *opts, q], capture_output=True, text=True)
    got = list(csv.reader(io.StringIO(r.stdout)))[1:]
    if r.returncode or [x or [''] for x in got] != want: bad += 1; print('BAD', opts, q, r.stderr[-300:], got[:2], want[:2], flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
