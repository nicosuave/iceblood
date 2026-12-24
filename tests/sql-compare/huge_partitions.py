# huge_partitions.py BIN SEED N: random windows whose partitions are larger than the memory limit against DuckDB: no PARTITION BY, few
# partitions, or one with most rows. Keys and values have nulls, ties, doubles, texts and numbers past 64 bits.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; db = duckdb.connect()
T = tempfile.TemporaryDirectory(prefix='iceblood-windows-')
tables = []
for k, n in enumerate([20000, 60000, 90000]):
    path = f'{T.name}/t{k}.parquet'
    db.execute(f"COPY (SELECT i, hash(i + {seed}) % 1000 a, CASE WHEN hash(i) % 9 = 0 THEN NULL ELSE (hash(i * 3) % 50000)::INT - 25000 END v, 'text ' || hash(i * 5) % 3000 s, (hash(i * 7) % 400) * 0.25 - 50 d, repeat('x', (hash(i) % 60)::INT) pad FROM range({n}) t(i)) TO '{path}' (ROW_GROUP_SIZE 8192)")
    tables.append(path)
KEYS = [None, None, 'i % 2', 'CASE WHEN a < 900 THEN 0 ELSE a END', "CASE WHEN a < 800 THEN 'most' WHEN a < 850 THEN NULL ELSE s END", "a % 3, i % 2", '(i % 2)::HUGEINT * 100000000000000000000', '1']
ORDERS = ['i', 'a', 'v', 'd', 's', "DATE '2020-01-01' + a::INT", 'v::HUGEINT * 100000000000000000000', 'a % 2', 'a % 3, v', '7, a']
def call(by, order):
    way = lambda: C(['', ' DESC']) + C(['', ' NULLS FIRST', ' NULLS LAST'])
    keys = [f'{o}{way()}' for o in order.split(', ')] if order else []
    # With `i` at the end no two rows are level.
    tied, sure = ', '.join(keys), ', '.join(keys + ['i'])
    part = f'PARTITION BY {by} ' if by else ''
    x = C(['v', 'a', 'i', 'v::HUGEINT * 100000000000000000000', 'v / 4.0::DECIMAL(4, 1)', 'd::DECIMAL(9, 2)', "DATE '2020-01-01' + a::INT", 's'])
    number = C(['v', 'a', 'i', 'v::HUGEINT * 100000000000000000', 'd::DECIMAL(9, 2)'])
    agg = C([f'sum({number})', f'min({number})', f'max({number})', 'count(*)', f'count({x})', f'avg({C(["v", "a"])})'])
    # Results in doubles that depend on the order of adding are left out.
    kinds = [lambda: f'row_number() OVER ({part}ORDER BY {sure})', lambda: f'{C(["rank", "dense_rank", "percent_rank", "cume_dist"])}() OVER ({part}ORDER BY {tied or "a"})', lambda: f'ntile({C([1, 7, 1000])}) OVER ({part}ORDER BY {sure})',
             lambda: f'{C(["lag", "lead"])}({x}{C(["", ", 1", ", 3", ", 700", ", 5000", ", 2, NULL"])}) OVER ({part}ORDER BY {sure})', lambda: f'lag(v, 2, a) OVER ({part}ORDER BY {sure})', lambda: f'lead(a, 9, i) OVER ({part}ORDER BY {sure})',
             lambda: f'{C(["first_value", "last_value"])}({x}) OVER ({part}ORDER BY {sure})', lambda: f'{agg} OVER ({part}ORDER BY {tied or "a"})', lambda: f'{agg} OVER ({part}ORDER BY {sure} ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)',
             lambda: f'{agg} OVER ({part})', lambda: f'{agg} OVER ({part}ORDER BY {sure} ROWS BETWEEN 3 PRECEDING AND CURRENT ROW)', lambda: f'{agg} OVER ({part}ORDER BY {sure} ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)']
    return C(kinds)()
def show(v):
    if v is None or v == 'NULL': return 'NULL'
    try: return '%.12g' % float(v)
    except (TypeError, ValueError): return str(v)
bad = 0
for _ in range(N):
    by, order = C(KEYS), C(ORDERS)
    calls = [call(by if R.random() < .85 else C(KEYS), order if R.random() < .7 else C(ORDERS)) for _ in range(C([1, 1, 2, 3, 5]))]
    q = f"SELECT i, {', '.join(calls)}{C(['', ', pad', ', s'])} FROM '{C(tables)}' {C(['', '', 'WHERE a % 10 > 0'])} ORDER BY i"
    opts = C([['--memory', '1'], ['--memory', '1'], ['--memory', '2', '--workers', '1'], ['--memory', '4'], []])
    want = [[show(v) for v in x] for x in db.execute(q).fetchall()]
    r = subprocess.run([BIN, '--no-init', *opts, q], capture_output=True, text=True)
    got = [[show(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]]
    if r.returncode or got != want:
        bad += 1; print('BAD', opts, q, r.stderr[-300:], [(x, y) for x, y in zip(got, want) if x != y][:2], len(got), len(want), flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
