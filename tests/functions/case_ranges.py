# case_ranges.py BIN SEED N: CASE with one condition of ranges and other conditions, over numbers, decimals past 64 bits, dates and timestamps with
# and without nulls, whose branches may be null or fail, as results, below aggregates and in groupings, against DuckDB. Plain and with one worker.
import csv, io, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); db = duckdb.connect(); D = tempfile.TemporaryDirectory()
for name, rows in [('big', 30011), ('small', 77)]:
    db.execute(f"""copy (select i id, (hash(i, 1) % 40)::int - 20 a, if(hash(i, 2) % 7 = 0, null, (hash(i, 2) % 40)::int - 20) n, (hash(i, 3) >> 2)::bigint - 2305843009213693952 b,
        case hash(i, 4) % 5 when 0 then 9223372036854775807 when 1 then -9223372036854775808 else hash(i, 4) % 9 end::bigint e, ((hash(i, 5) % 4000)::int / 100 - 20)::decimal(9, 2) p,
        if(hash(i, 6) % 9 = 0, null, (hash(i, 6)::hugeint * 1000 - 9223372036854775807000)::decimal(30, 2)) w, if(hash(i, 7) % 9 = 0, null, date '2024-01-01' + (hash(i, 7) % 600)::int) as day,
        timestamp '2024-01-01' + to_microseconds((hash(i, 8) % 50000000000000)::bigint) ts, ((hash(i, 9) % 40)::int - 20)::double f, 'w' || hash(i, 10) % 5 s
        from range({rows}) x(i)) to '{D.name}/{name}.parquet' (row_group_size 9000)""")
CONSTANTS = {'a': lambda: R.randint(-22, 22), 'n': lambda: R.randint(-22, 22), 'b': lambda: R.randint(-2**61, 2**61), 'e': lambda: R.choice([0, 3, 8, 2**63 - 1, 2**63 - 2, -2**63 + 1]), 'p': lambda: R.choice([R.randint(-22, 22), f'{R.uniform(-22, 22):.2f}', f'{R.uniform(-22, 22):.4f}']),
    'w': lambda: R.choice([0, 5, f'{R.randint(-9 * 10**21, 9 * 10**21)}.25', 2**63 - 1]), 'day': lambda: f"date '2024-0{R.randint(1, 9)}-01'", 'ts': lambda: R.choice([f"timestamp '2024-0{R.randint(1, 9)}-01 12:00:00'", f"date '2025-0{R.randint(1, 9)}-01'"]), 'f': lambda: R.randint(-22, 22), 'a + n': lambda: R.randint(-30, 30)}


def condition():
    x = R.choice(list(CONSTANTS)); c = CONSTANTS[x]
    one = lambda: R.choice([f'{x} {R.choice(["<", "<=", ">", ">=", "=", "<>"])} {c()}', f'{c()} {R.choice(["<", "<=", ">", ">="])} {x}'])
    out = R.choice([one, lambda: f'{one()} and {one()}', lambda: f'{x} between {c()} and {c()}', lambda: f"{one()} and s = 'w1'", lambda: f"s <> 'w2' and {one()} and {one()}", lambda: f'{one()} or a = 3', lambda: f'not ({one()})', lambda: f'{one()} and n is not null'])()
    return out


def case():
    t = R.choice([['a', 'n', '1', '0', '100 // nullif(a, 0)', 'n + 1'], ['a', 'n', '1', '0'], ['p', 'w', '0', 'p * 2'], ['b // 3', 'e', '0'], ['day', 'ts::date'], ['s', "'x'", 'upper(s)'], ['f', 'sqrt(abs(f))', '0'], ['ts', "timestamp '2024-01-01'"]])
    return f"case when {condition()} then {R.choice(t)} {R.choice(['', 'else null ', 'else ' + R.choice(t) + ' ', 'else ' + R.choice(t) + ' '])}end", t


def query():
    t = f"'{D.name}/{R.choice(['big', 'big', 'small'])}.parquet'"; f = R.choice(['', '', ' where a > 5', ' where n is not null'])
    made = [case() for _ in range(R.choice([1, 2, 5]))]
    if R.random() < .4: return f"select id, {', '.join(c for c, _ in made)} from {t}{f} order by id"
    aggs = [f"{R.choice(['count', 'min', 'max'] + (['sum', 'sum'] if k[0] in ('a', 'p', 'f') else []))}({c})" for c, k in made]
    by = R.choice(['', 's', 's', 'a', 'id % 3000'])
    return f"select {by + ', ' if by else ''}{', '.join(aggs)} from {t}{f}{' group by 1 order by 1' if by else ''}"


def norm(v):
    if v is None or v == 'NULL': return 'NULL'
    if ':' in str(v): return str(v).rstrip('0').rstrip('.') if '.' in str(v) else str(v)
    try: return '%.9g' % float(v) if '.' in str(v) or 'e' in str(v) else str(int(v))
    except (ValueError, TypeError): return str(v)


def ours(job):
    q, extra = job
    r = subprocess.run([BIN, '--no-init', '--mode', 'csv', *extra, q], capture_output=True, text=True)
    return r.returncode, [[norm(v) for v in x] for x in csv.reader(io.StringIO(r.stdout))][1:], r.stderr[-300:]


bad = refused = 0
queries = [query() for _ in range(N)]
with ThreadPoolExecutor(4) as pool:
    for q, (code, got, err) in zip(queries, pool.map(ours, [(q, R.choice([[], [], ['--workers', '1']])) for q in queries])):
        try: want = [[norm(v) for v in x] for x in db.execute(q).fetchall()]
        except duckdb.Error as e:
            refused += 1
            if code == 0: bad += 1; print('BAD only DuckDB refuses', q, str(e)[:200], flush=True)
            continue
        if code or got != want:
            bad += 1; at = next((i for i, (x, y) in enumerate(zip(got, want)) if x != y), None)
            print('BAD', q, err, len(got), len(want), at is not None and (got[at], want[at]), flush=True)
print(f'{N} queries, {bad} differ, {refused} that both refuse')
sys.exit(bool(bad))
