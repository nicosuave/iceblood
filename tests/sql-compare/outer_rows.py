# outer_rows.py BIN SEED N: the first few rows of each partition of tables of 2 million rows: arg_min(x, y, n), arg_max(x, y, n), list(x ORDER BY y)[1:n],
# also several of them in different orders, with FILTER and beside other aggregates, and row_number() or rank() <= n, by text, integer and two keys, rows in
# and against the order asked for and shuffled, with nulls and partitions that have too few values, against DuckDB. It prints how many
# drop rows in the scan.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

csv.field_size_limit(1 << 30)
BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-outer-rows-'); db = duckdb.connect()
ROWS = 2_000_000
for k, (parts, at) in enumerate([(23, 'n'), (400, f'{ROWS} - n'), (3000, 'n * 7919 % 2500009'), (30_000, 'n')]):
    # `ts`, `o`, `x` and `v` differ within the table where they aren't null. Partitions 3, 10, .. have hardly any values, 5 none.
    db.execute(f"""COPY (SELECT CASE WHEN p % 61 <> 9 THEN p::INTEGER END g, ('p' || p % 97) s, (p % 3)::TINYINT f, n::INTEGER n, CASE WHEN r THEN v END o, CASE WHEN r THEN TIMESTAMP '2026-01-01' + INTERVAL 1 SECOND * v END ts,
        CASE WHEN r THEN (v - 500000) / 8.0 END x, CASE WHEN n % 5 <> 2 THEN 't' || v % 700 END t, CASE WHEN n % 4 <> 1 THEN (v % 1000)::DECIMAL(9, 2) END m, n % 2 = 0 b
        FROM (SELECT n, p, v, p <> 5 AND (p % 7 <> 3 OR n < {parts * 2}) r FROM (SELECT n, n * 31 % {parts} p, {at} v FROM range({ROWS}) q(n))) ORDER BY n) TO '{T}/t{k}.parquet'""")
def order(): return C(['o', 'ts', 'ts', 'x', '-o'])
def rest(): return C(['', ' DESC', ' DESC', ' DESC NULLS LAST', ' NULLS LAST', ' NULLS FIRST', ' DESC NULLS FIRST'])
def listed():
    y, n, x = order(), C([1, 1, 2, 3, 5, 16, 17]), C(['t', 't', 'm', 'n', 'o', 'b'])
    keep = C(['', '', '', '', ' FILTER (b)', ' FILTER (n % 3 = 0)', ' FILTER (t IS NOT NULL)'])
    kind = R.random()
    if kind < .7: return f'{C(["arg_min", "arg_max"])}({x}, {y}, {n}){keep}'
    # Rows without a value to go by are level.
    lists = f"(list({x} ORDER BY {y}{rest()}, n){keep})"
    if kind < .85: return f'{lists}[{C([1, 1, 2])}:{n + 1}]'
    return f'{lists}[{n}]' if kind < .95 else f'len({lists})'
def query():
    k = C([0, 0, 1, 1, 2, 2, 3]); t = f"'{T}/t{k}.parquet'"
    keys = C(['s', 's', 'g', 'g', 's, f', 'g, s'])
    where = C(['', '', '', '', ' WHERE b', ' WHERE n > 200000', ' WHERE n < 1000', ' WHERE t IS NOT NULL'])
    if R.random() < .6:
        calls = [listed() for _ in range(C([1, 1, 2, 2, 3]))]
        calls += [C(['count(*)', 'sum(m)', 'max(t)', 'count(DISTINCT f)', 'max(o, 2)']) for _ in range(C([0, 0, 0, 1, 2]))]
        R.shuffle(calls)
        return f'SELECT {keys}, {", ".join(f"{c} c{i}" for i, c in enumerate(calls))} FROM {t}{where} GROUP BY {keys}{C(["", "", " HAVING count(*) > 20000"])}'
    n = C([1, 2, 3, 5, 10, 16])
    call = C(['row_number', 'row_number', 'rank'])
    y = order() + rest() + (', n' if call == 'row_number' else '')
    some = C(['n', 'n, t', 'm, t, x', 'count(*) OVER (PARTITION BY s) c, n'])
    return f'SELECT {keys}, {some} FROM {t}{where} QUALIFY {call}() OVER (PARTITION BY {keys} ORDER BY {y}) <= {n}{C(["", "", " AND b"])}'
def plain(v):
    if v is None: return 'NULL'
    if isinstance(v, (list, tuple)): return '[' + ', '.join(map(plain, v)) + ']'
    return ('true' if v else 'false') if isinstance(v, bool) else str(v)
bad = refused = fired = 0
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
    try: want = sorted([plain(v) for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; continue
    how = C([[], [], ['--workers', '1'], ['--memory', '100']])
    p = subprocess.run([BIN, *how, q], capture_output=True, text=True, timeout=300)
    fired += 'are dropped in the scan' in (lambda s: s.stdout + s.stderr)(subprocess.run([BIN, '--stats', '--mode', 'trash', *how, q], capture_output=True, text=True, timeout=300))
    got = sorted(g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    if p.returncode or got != want:
        bad += 1; print('BAD', q, p.stderr[:300], [(g, w) for g, w in zip(got, want) if g != w][:1], len(got), len(want), flush=True)
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB, {fired} drop rows in the scan')
sys.exit(bad > 0)
