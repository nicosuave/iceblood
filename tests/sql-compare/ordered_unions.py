# ORDER BY .. LIMIT over UNION ALL, whose branches start together unless their filters or bounds put them behind what has begun:
# tables split by the key or not, files with and without overlap, nulls first and last, against DuckDB and `--without bar`.
# BIN SEED N
from place import TESTS
import sys, random, subprocess, duckdb, csv, io, os
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect()
D = f'{TESTS}/ordered-unions'
if not os.path.exists(D):
    os.makedirs(D)
    for n in range(4):
        key = f'i + {n * 30000}' if n < 3 else '(i * 7919) % 120000'
        c.execute(f"""copy (select i id, nullif({key}, {n * 30000 + 77}) k, date '2020-01-01' + (({key}) // 40)::int d, 'n' || lpad((({key}) // 9)::text, 6, '0') s, (i * 31) % 100 q
            from range(30000) t(i)) to '{D}/f{n}.parquet' (row_group_size 4096)""")
FILES = [f"'{D}/f{n}.parquet'" for n in range(4)] + [f"'{D}/f[012].parquet'", f"'{D}/f*.parquet'"]


def literal(col, at):
    return {'k': str(at), 'd': f"date '2020-01-01' + {at // 40}", 's': f"'n{at // 9:06d}'"}[col]


def branch(col, where):
    more = C(['', '', ' and q < 50', ' and q = 7', ' and q < 0', ' and id % 1000 = 3'])
    return f"select {col} x, q from {C(FILES)} where {where}{more}"


def query():
    col, parts = C('kkds'), []
    if R.random() < .6:
        ends = sorted(R.randrange(120000) for _ in range(C([1, 1, 2, 3])))
        parts.append(branch(col, f'{col} < {literal(col, ends[0])}'))
        for a, b in zip(ends, ends[1:]): parts.append(branch(col, f'{col} >= {literal(col, a)} and {col} < {literal(col, b)}'))
        parts.append(branch(col, f'{col} >= {literal(col, ends[-1])}'))
    else:
        parts = [branch(col, C(['true', f'{col} > {literal(col, R.randrange(120000))}', f'{col} is null or q > 90'])) for _ in range(C([2, 3, 4]))]
    R.shuffle(parts)
    limit = f"limit {C([1, 5, 100, 5000, 70000])}{C(['', '', ' offset 10'])}"
    return f"select x from ({' union all '.join(parts)}) order by x {C(['', 'desc'])} {C(['nulls last', 'nulls last', 'nulls first'])} {limit}"


def ours(q, *flags):
    r = subprocess.run([B, '--no-init', *flags, q], capture_output=True, text=True, timeout=60)
    return r.stderr[-300:] if r.returncode else [x[0] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]]


ok = bad = 0
for _ in range(N):
    q = query()
    want = ['NULL' if x is None else str(x) for x, in c.execute(q).fetchall()]
    got, other = ours(q), ours(q, '--without', 'bar')
    if got == want == other: ok += 1
    else: bad += 1; print('BAD', q, '\n  ', str(got)[:200], '\n  ', str(want)[:200], '\n  ', str(other)[:200], flush=True)
print(seed, 'ok', ok, 'bad', bad)
sys.exit(bool(bad))
