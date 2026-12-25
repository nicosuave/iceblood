# averages.py BIN SEED N: averages beside other aggregates in any order, over left joins, where they are made of a sum and a count that are
# grouped before the join, and beside distinct counts, against DuckDB.
import math, os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
home = tempfile.mkdtemp()
many = R.choice([300, 5000, 90_000])
db.execute(f"""copy (select i, (hash(i) % {many})::int k, case when hash(i + 1) % 7 = 0 then null else (hash(i + 2) % 100000)::bigint - 50000 end x,
    case when hash(i + 3) % 9 = 0 then null else ((hash(i + 4) % 1000000)::bigint - 300000)::decimal(12, 2) / 4 end::decimal(12, 2) d,
    case when k % 11 = 0 then null else i % 1000 / 8 end::double f, (hash(i + 5) % 40)::int u, 'v' || (hash(i + 6) % 60) t, (hash(i + 7) % 90)::tinyint s
    from (select i, (hash(i) % {many})::int k from range(400000) r(i)) q) to '{home}/t.parquet' (row_group_size {R.choice([20000, 122880])})""")
db.execute(f"copy (select i id, (i % {R.choice([3, 900, 40000])})::int g, 'n' || i % 50 name from range({many * 2}) r(i)) to '{home}/c.parquet'")
T, C = f"'{home}/t.parquet'", f"'{home}/c.parquet'"


def aggregates(p, distinct):
    out = []
    for _ in range(R.randint(2, 5)):
        c = R.choice(['x', 'x', 'd', 'f', 's', 'x + 3', 'x * 2 - 1', 'd * 2'])
        for v in 'xdfs': c = c.replace(v, p + v) if c.split(' ')[0] == v else c
        only = R.choice(['', '', '', f' filter (where {p}u < 20)', f' filter (where {p}x is null)'])
        out += [f'{a}({c}){only}' for a in R.sample(['count', 'sum', 'avg', 'min', 'max'], R.randint(1, 4))]
    if not any(a.startswith('avg') for a in out): out.append(f'avg({p}x)')
    if distinct: out += [f"{R.choice(['count', 'count', 'min'])}(distinct {p}{distinct})"] * 1
    R.shuffle(out)
    return out


def query():
    kind = R.choice(['plain', 'distinct', 'left', 'left'])
    having = R.choice(['', '', '', ' having avg(x) > 10', ' having count(x) > 3'])
    if kind == 'left':
        keys = R.choice(['c.id', 'c.id', 'c.g', 'c.name', 'c.g, c.name'])
        aggs = aggregates('t.', None)
        return keys.count(',') + 1, f"select {keys}, {', '.join(aggs)} from {C} c left join {T} t on c.id = t.k{R.choice(['', '', ' and t.u < 9'])} group by {keys}{having.replace('(x)', '(t.x)')}"
    keys = R.choice(['k', 'k', 'k, u', 't', 'u', 'k, t'])
    aggs = aggregates('', R.choice(['u', 't', 's', 'x']) if kind == 'distinct' else None)
    return keys.count(',') + 1, f"select {keys}, {', '.join(aggs)} from {T}{R.choice(['', '', ' where u < 30'])} group by {keys}{having}"


def same(a, b):
    if a == b: return True
    try: return math.isclose(float(a), float(b), rel_tol=1e-11, abs_tol=1e-9)
    except ValueError: return False


ok = bad = 0
for _ in range(N):
    n, q = query()
    q += ' order by ' + ', '.join(str(i + 1) for i in range(n))
    want = ['NULL' if v is None else str(v) for row in db.execute(q).fetchall() for v in row]
    more = R.choice([['--workers', '1'], ['--workers', '3'], [], ['--memory', '100']])
    p = subprocess.run([BIN, '--no-init', *more, q], capture_output=True, text=True)
    got = [v for l in p.stdout.split('\n')[1:-1] for v in l.split(',')] if p.returncode == 0 else []
    if len(got) != len(want) or not all(map(same, got, want)):
        bad += 1
        print('BAD', more, q, [(g, w) for g, w in zip(got, want) if not same(g, w)][:3], len(got), len(want), p.stderr[-300:], flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad)
sys.exit(bad > 0)
