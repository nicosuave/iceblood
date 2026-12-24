# listed_once.py BIN SEED N: list, string_agg and their like of different values beside other aggregates, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
home = tempfile.mkdtemp()
FILES = []
for n, k in ((0, 3), (1, 3), (200, 7), (20000, 30)):
    path = os.path.join(home, f't{n}.parquet')
    c = lambda s, m, p: f'case when hash(i * 3 + {s}) % 100 < {p} then null else (hash(i + {s}) % {m})::bigint end'
    db.execute(f"""copy (select i::bigint i, {c(1, k, 10)} g, {c(2, 4, 0)} h, {c(3, k, 15)} n, 'v' || {c(4, 12, 15)} t, date '2024-01-01' + ({c(5, 9, 15)})::int d,
        (({c(6, 50, 10)}) / 4)::decimal(9, 2) m, ({c(7, 2, 10)}) = 1 b, {{'a': ({c(8, 3, 10)}), 'b': 'x'}} s from range({n}) r(i)) to '{path}' (row_group_size 2048)""")
    FILES.append(f"'{path}'")


def listed(v):
    keep = f' filter (where {R.choice(["h < 2", "n > 1", "b", "false", "t is not null"])})' if R.random() < 0.3 else ''
    # With no order of its own a list is sorted, as any order is right.
    order = R.choice(['', f' order by {v}', f' order by {v} desc', f' order by {v} desc nulls last', f' order by {v} nulls first'])
    f = R.choice(['list', 'array_agg', 'string_agg', 'string_agg'])
    if v == 's': f, order = 'list', ''
    if f == 'string_agg': return f"string_agg(distinct {v}::varchar, '|' order by {v}::varchar{R.choice(['', ' desc'])}){keep}"
    call = f'{f}(distinct {v}{order}){keep}'
    return f'list_sort({call})' if not order or 'nulls' not in order else call


def other(v):
    keep = f' filter (where {R.choice(["h = 1", "n > 1", "b"])})' if R.random() < 0.25 else ''
    c = R.choice('inm')
    return R.choice([f'count(*){keep}', f'sum({c}){keep}', f'min({R.choice("intd")}){keep}', f'max({R.choice("intd")}){keep}', f'count(t){keep}', f'bit_xor(i){keep}', f'count(distinct {v})', f'count(distinct {v})',
        f'count(distinct {R.choice("ntd")})', f'avg({c})', f'max(distinct {v})' if v != 's' else 'count(*)', f'sum(distinct {v})' if v in 'nm' else 'min(i)'])


def query():
    v = R.choice(['n', 't', 't', 'd', 'm', 'b', 'n % 3', 'upper(t)', 's'])
    keys = R.choice([[], ['g'], ['g'], ['h'], ['g', 'h'], ['g % 2'], ['d'], ['t'], ['b']])
    items = [listed(v) for _ in range(R.choice([1, 1, 1, 2]))] + [other(v) for _ in range(R.choice([0, 1, 1, 2, 3]))]
    if R.random() < 0.1: items.append(listed(R.choice('ntd')))
    R.shuffle(items)
    where = R.choice(['', '', '', ' where i % 3 = 0', ' where g = 1', ' where false'])
    group = f' group by {", ".join(keys)}' if keys else ''
    having = R.choice([' having count(*) > 2', f' having count(distinct {v}) > 1', ' having sum(i) > 100']) if R.random() < 0.25 else ''
    rows = f'(select * from {R.choice(FILES)}{R.choice(["", "", " order by i"])})'
    return f'select {", ".join(f"coalesce(({x})::varchar, 'NULL')" for x in keys + items)} from {rows} q{where}{group}{having}'


ok = bad = skipped = refused = looked = used = 0
for i in range(N):
    q = query()
    try: want = sorted([str(v) for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error: skipped += 1; continue
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    if 'supported' in p.stderr or "doesn't take" in p.stderr: refused += 1; continue
    got = sorted(list(csv.reader(io.StringIO(p.stdout)))[1:])
    if p.returncode or got != want:
        bad += 1
        print('BAD', q.replace(home, ''), p.stderr[-300:], len(got), len(want), next(((a, b) for a, b in zip(got, want) if a != b), ''), flush=True)
    else: ok += 1
    if i % 5 == 0:
        looked += 1
        plan = subprocess.run([BIN, '--no-init', 'explain ' + q], capture_output=True, text=True).stdout
        used += plan.count('aggregate') > 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'not supported', refused, 'grouped first', f'{used} of {looked}')
sys.exit(bad > 0 or skipped + refused > N / 2 or used < looked / 4)
