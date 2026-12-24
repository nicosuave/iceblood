# ranked_texts.py BIN SEED N: random windows over joins and unions with texts that nearly all differ, whose other text columns
# are then grouped, joined, compared, made distinct, ordered or ranked again, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-ranked-'); db = duckdb.connect()
tables = []
for k in range(3):
    n = C([20000, 60000, 150000])
    # A text of these columns comes back a few times, far apart, so that several workers see it.
    text = lambda: C([f"md5((i * {R.randrange(1, 99, 2)} % {n // C([1, 2, 3])})::VARCHAR)", f"'t' || (i % {n - R.randrange(1, 5000)})", f"'k' || (i % {C([3, 500])})"])
    some = lambda e: C([e, f'CASE WHEN hash(i + {R.randrange(99)}) % 9 = 0 THEN NULL ELSE {e} END'])
    path = f'{T}/t{k}.parquet'
    db.execute(f"""COPY (SELECT i, {some(text())} a, {some(text())} b, {some(text())} c, i % {C([7, 5000, n // 2])} k, (hash(i) % 100)::INT x
        FROM range({n}) r(i)) TO '{path}' (ROW_GROUP_SIZE {C([5000, 20000, 122880])}{C(['', ', DICTIONARY_SIZE_LIMIT 1'])})""")
    tables.append(f"'{path}'")
def source():
    s, t = C(tables), C(tables)
    return C([f"SELECT i, a, b, c, k, x FROM {s}",
        f"SELECT i, a, b, c, k, x FROM {s} UNION ALL SELECT i + 1000000, b, a, c, k, x FROM {t}",
        f"SELECT l.i, l.a, r.b, r.c, l.k, l.x FROM {s} l {C(['', 'LEFT '])}JOIN {t} r ON l.i = r.i",
        f"SELECT l.i, r.a, l.b, r.c, l.k, l.x FROM {s} l {C(['', 'LEFT '])}JOIN (SELECT i, a, b || '' b, c FROM {t} WHERE x < 60) r ON l.i = r.i"])
def ranked(src):
    part, order = C(['a', 'a', 'k', 'b', 'k, a', '']), C(['x, i', 'i DESC', 'c, i', 'a DESC, i'])
    call = C(['row_number()', 'row_number()', 'count(*)', 'lag(b)', 'max(c)', 'first_value(a)'])
    over = f"({'PARTITION BY ' + part + ' ' if part else ''}ORDER BY {order})"
    where = C(['', '', 'WHERE r = 1', 'WHERE r <= 3']) if call == 'row_number()' else ''
    return f"SELECT * FROM (SELECT *, {call} OVER {over} r FROM ({src})) {where}"
def query():
    q = ranked(source())
    if C([0, 0, 1]): q = f"SELECT i, a, b, c, k, x, r FROM (SELECT i, a, b, c, k, x FROM ({q})) JOIN (SELECT i, r FROM ({q})) USING (i)"
    elif C([0, 1]): q = f"SELECT i, a, b, c, k, x, row_number() OVER (PARTITION BY {C(['c', 'b', 'k'])} ORDER BY i) r FROM ({q})"
    v, w = C(['a', 'b', 'c']), C(['a', 'b', 'c'])
    return f"WITH w AS ({q}) " + C([
        f"SELECT count(*), sum(n), max(n) FROM (SELECT {v}, count(*) n FROM w GROUP BY {v})",
        f"SELECT count(DISTINCT {v}), count(DISTINCT {w}), min({v}), max({w}) FROM w",
        f"SELECT count(*), count({v}) FROM (SELECT DISTINCT {v}, {w} FROM w)",
        f"SELECT count(*), sum(w.i) FROM w JOIN {C(tables)} t ON w.{v} = t.{w} WHERE t.x < 5",
        f"SELECT count(*), sum(i) FROM w WHERE {v} {C(['IN', 'NOT IN'])} (SELECT {w} FROM {C(tables)} WHERE x < 20 AND {w} IS NOT NULL)",
        f"SELECT count(*), sum(i) FROM w WHERE {C(['a = b', 'a = c', 'b <> c', 'a < c', 'b IS NOT DISTINCT FROM c'])}",
        f"SELECT i, {v}, {w} FROM w ORDER BY {v} {C(['', 'DESC'])} NULLS LAST, i LIMIT {C([20, 500])}",
        f"SELECT count(*) FROM (SELECT {v} FROM w {C(['EXCEPT', 'INTERSECT', 'UNION'])} SELECT {w} FROM {C(tables)})",
        f"SELECT sum(q), max(q) FROM (SELECT dense_rank() OVER (ORDER BY {v}) q FROM w)",
        f"SELECT i, a, b, c, r FROM w WHERE i % 50 = 0 ORDER BY i, a, b, c, r"])
def norm(x): return 'NULL' if x is None else str(x)
bad = 0
for _ in range(N):
    q, opts = query(), C([[], [], [], ['--workers', '1'], ['--memory', '8']])
    want = [[norm(v) for v in x] for x in db.execute(q).fetchall()]
    r = subprocess.run([BIN, '--no-init', '--temp', T, *opts, q], capture_output=True, text=True)
    if r.returncode and '--memory' in opts and 'out of memory' in r.stderr: continue
    got = [x for x in csv.reader(io.StringIO(r.stdout))][1:]
    if r.returncode or got != want:
        bad += 1; at = next((j for j, (x, y) in enumerate(zip(got, want)) if x != y), None)
        print('BAD', opts, q, r.stderr[-300:], len(got), len(want), got[at] if at is not None else '', want[at] if at is not None else '', flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
