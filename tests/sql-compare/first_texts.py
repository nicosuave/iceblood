# Differential test against DuckDB of the first groups and rows in the order of texts: GROUP BY and DISTINCT with ORDER BY .. LIMIT, and top-N.
# BIN SEED N. Texts share their first bytes, have few to many different values, nulls, and are sorted, clustered or scattered over the row groups of
# several files, so that the scan drops rows past the last text wanted, stops doing so where most pass, and starts again.
from place import TESTS
import sys, random, subprocess, duckdb, csv, io, tempfile
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect(); tmp = tempfile.TemporaryDirectory(); tables = []
def text(kinds):
    """Texts of `kinds` values, whose first 8 bytes say little or much."""
    n = {'rising': f'i * {kinds} // n', 'scattered': f'(i * 7919) % {kinds}', 'clustered': f'(i // 3000 * 31) % {kinds}', 'skewed': f'(pow(((i * 7919) % 1000) / 1000.0, 5) * {kinds})::int'}[C(['rising', 'scattered', 'scattered', 'clustered', 'skewed'])]
    t = C([f"'category_' || ({n})", f"({n})::varchar", f"'v' || lpad(({n})::varchar, 6, '0')", f"repeat('ab', ({n}) % 9) || ({n})", f"case when ({n}) % 7 = 0 then '' else 'é' || ({n}) end"])
    return C([t, t, f'case when i % {C([2, 9, 5000])} = 1 then null else {t} end'])
def table():
    n = C([30000, 100000, 250000]); path = f'{tmp.name}/t{len(tables)}'
    cols = ', '.join(f'{text(C([1, 3, 20, 20, 300, 5000, 90000]))} {k}' for k in 'abd')
    order = C(['', '', 'order by a', 'order by b desc'])
    c.execute(f"copy (select i, {cols}, (i * 31) % 1000 x, (i % 97)::decimal(9, 2) m, i % 4 f from (select {n} n), range({n}) t(i) {order}) to '{path}' (format parquet, partition_by (f), row_group_size {C([4096, 20000, 60000])})")
    tables.append(f"read_parquet('{path}/*/*.parquet')"); return tables[-1]
def gen():
    t = C(tables) if tables and R.random() < .8 else table()
    keys = R.sample(['a', 'b', 'd'], C([1, 1, 1, 2, 2, 3])); way = lambda k: f"{k}{C(['', '', ' desc'])}{C(['', '', ' nulls first', ' nulls last'])}"
    order = ', '.join(way(k) for k in keys); limit = f"limit {C([1, 2, 5, 10, 19, 100, 1000])}{C(['', '', '', f' offset {C([1, 7])}'])}"
    where = C(['', '', '', f'where x < {C([5, 300, 900])}', f"where {C(keys)} > {C([repr('category_1'), repr('v'), repr('2')])}", f'where {C(keys)} is not null', "where b <> 'category_1'"])
    kind = C(['group', 'group', 'group', 'group', 'distinct', 'top', 'join', 'approx', 'having'])
    ks = ', '.join(keys)
    aggs = C(['count(*)', 'sum(x), min(i)', 'max(m), count(distinct x)', 'min(d), max(a)', 'sum(m) filter (where x > 500), count(b)'])
    if kind == 'group': return f'select {ks}, {aggs} from {t} {where} group by {ks} order by {order} {limit}'
    if kind == 'distinct': return f'select distinct {ks} from {t} {where} order by {order} {limit}'
    if kind == 'top': return f'select {ks}, i from {t} {where} order by {order}, i {limit}'
    if kind == 'join': return f"select {', '.join('t.' + k for k in keys)}, count(*), sum(y) from {t} t join (select range x, range % 7 y from range(0, 1000, {C([1, 3])})) u using (x) {where} group by {', '.join('t.' + k for k in keys)} order by {', '.join('t.' + o for o in order.split(', '))} {limit}"
    if kind == 'approx': return f'select {ks}, approx_count_distinct(i % 400) from {t} {where} group by {ks} order by {order} {limit}'
    return f'select {ks}, sum(x) from {t} {where} group by {ks} having count(*) > {C([1, 100, 20000])} order by {order} {limit}'
ok = bad = 0
for _ in range(N):
    q = gen(); want = [['NULL' if v is None else str(v) for v in r] for r in c.execute(q.replace('approx_count_distinct(', 'count(distinct ')).fetchall()]
    p = subprocess.run([B, '--no-init', '--mode', 'csv', '--workers', C(['1', '4']), q], capture_output=True, text=True)
    csv.field_size_limit(10**9); got = [] if p.returncode else [r or [''] for r in csv.reader(io.StringIO(p.stdout))][1:]
    if p.returncode or got != want: bad += 1; print('BAD', q, p.stderr[-300:] if p.returncode else [(a, b) for a, b in zip(got, want) if a != b][:3] or (len(got), len(want)))
    else: ok += 1
print(f'{seed}: {ok + bad} queries, {bad} bad'); sys.exit(bad > 0)
