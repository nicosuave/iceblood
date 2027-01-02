# TPC-H Q21 in many forms: a table's rows of which no other row of the key that passes the filter differs, though one that doesn't may, counted
# under joins, in files sorted by the key and not, with nulls, against DuckDB and `--without one-scan`, and once more with the pages in memory.
# Prints how many read a scan less, and how many of those read it again then.
# BIN SEED N
from place import TESTS
import sys, random, subprocess, duckdb, csv, io, os, re
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect()
D = f'{TESTS}/one-scan'
if not os.path.exists(D):
    os.makedirs(D)
    rows = """select nullif((i / 3)::bigint, 40) k, (hash(i + 11) % 2)::bigint j, nullif(hash(i) % 9, 8)::bigint s, (hash(i + 1) % 5)::bigint a, nullif(hash(i + 2) % 6, 5)::bigint b,
        date '2020-01-01' + (hash(i + 3) % 9)::int d, (hash(i + 4) % 9)::decimal(9, 2) m, (hash(i + 5) % 9)::double x from range(30000) t(i)"""
    c.execute(f"copy ({rows}) to '{D}/sorted.parquet' (row_group_size 2048)")
    c.execute(f"copy (select * from ({rows}) order by hash(k * 7 + a + b)) to '{D}/mixed.parquet' (row_group_size 4096)")
    c.execute(f"copy (select i ok, chr(65 + (hash(i) % 3)::int) st, i % 2 oj from range(9500) t(i)) to '{D}/o.parquet'")
    c.execute(f"copy (select i sk, date '2020-01-01' + i::int sd, i::decimal(9, 2) sm, i::double sx, 'n' || i % 4 n, i % 3 g from range(9) t(i)) to '{D}/s.parquet'")
if not os.path.exists(f'{D}/many.parquet'):
    # Keys with 1 to 200 rows, most of them with values of `s` that the small table lacks.
    c.execute(f"""copy (select nullif(k, 40) k, (hash(k, n) % 2)::bigint j, nullif(case when hash(k) % 3 = 0 then hash(k, n / 8) % 9 else hash(k, n + 7) % 40 end, 8)::bigint s,
        (hash(k, n + 1) % 5)::bigint a, nullif(hash(k, n + 2) % 6, 5)::bigint b, date '2020-01-01' + (hash(k, n + 3) % 30)::int d, (hash(k, n + 4) % 30)::decimal(9, 2) m, (hash(k, n + 5) % 30)::double x
        from (select k::bigint k, unnest(range((case when hash(k + 5) % 50 = 0 then 1 + hash(k) % 200 else 1 + hash(k) % 7 end)::bigint)) n from range(9000) t(k)) order by k, n) to '{D}/runs.parquet' (row_group_size 4096)""")
    c.execute(f"""copy (select i // 3 k, (hash(i) % 40)::bigint s, (hash(i + 1) % 5)::bigint a, (hash(i + 2) % 6)::bigint b from range(300000) t(i)) to '{D}/many.parquet' (row_group_size 4096)""")
    c.execute(f"copy (select * from '{D}/many.parquet' order by hash(k * 7 + a + b)) to '{D}/many-mixed.parquet' (row_group_size 4096)")


def query():
    t = f"'{D}/{C(['sorted', 'mixed', 'runs', 'runs'])}.parquet'"
    x, y = C([('s', 'sk')] * 5 + [('d', 'sd'), ('m', 'sm'), ('x', 'sx')])
    keys = C([['k'], ['k'], ['k'], ['k', 'j']])
    link = lambda q: [f'{q}.{k} = l1.{k}' for k in keys] + [f'{q}.{x} <> l1.{x}']
    late = C([['Q.a > Q.b']] * 4 + [['Q.a > Q.b', 'Q.a + Q.b > 3'], ['Q.a <> Q.b'], ['(Q.a >= Q.b or Q.b is null)']])
    base = C([[], [], [], ['Q.a > 0'], ['Q.k > 700']])
    of = lambda q, fs: [f.replace('Q.', q + '.') for f in fs]
    where = of('l1', base + late) + [f'l1.{x} = {y}']
    if R.random() < .1: where = of('l1', base) + [f'l1.{x} = {y}']
    where += [f"exists (select * from {t} l2 where {' and '.join(link('l2') + of('l2', base))})", f"not exists (select * from {t} l3 where {' and '.join(link('l3') + of('l3', base + late))})"]
    tables = [f"{t} l1", f"'{D}/s.parquet'"]
    if R.random() < .7:
        tables.append(f"'{D}/o.parquet'")
        where += ['ok = l1.k'] + C([[], ["st = 'A'"], ["st <> 'B'"], ['ok < 5000']])
    if R.random() < .5: where.append(C(["n = 'n1'", 'g = 0', 'sk < 6', "n <> 'n2'"]))
    if R.random() < .1: where.append('l1.a = 3')
    R.shuffle(where); R.shuffle(tables)
    by = C(['n', 'n', 'g', 'n, g', f'l1.{x}', 'l1.k', '1'])
    aggs = R.sample(['count(*)', 'count(*)', f'min(l1.{x})', 'max(l1.k)', 'min(n)', 'max(g)'], R.randrange(1, 4))
    if R.random() < .1: aggs.append(C(['sum(l1.a)', f'count(distinct l1.{x})', 'sum(g)', f'count(l1.{x})']))
    if by == '1': return f"select {', '.join(aggs)} from {', '.join(tables)} where {' and '.join(where)}"
    return f"select {by}, {', '.join(aggs)} from {', '.join(tables)} where {' and '.join(where)} group by {by}"


def ours(q, *flags):
    r = subprocess.run([B, '--no-init', '--stats', *flags, q], capture_output=True, text=True)
    if r.returncode: return r.stderr[-300:], 0
    return sorted(list(csv.reader(io.StringIO(r.stdout)))[1:]), len(re.findall(r'^scan .*rows read', r.stderr, re.M))


ok = bad = saved = back = some = 0
for _ in range(N):
    q = query()
    want = sorted(['NULL' if v is None else str(v) for v in x] for x in c.execute(q).fetchall())
    (got, scans), (other, more) = ours(q), ours(q, '--without', 'one-scan')
    warm, again = ours(q, '--repeat', '4')
    saved += scans < more; back += scans < more and again == more; some += len(want) > 0
    if got == want == other == warm: ok += 1
    else: bad += 1; print('BAD', q, '\n  ', str(got)[:300], '\n  ', str(want)[:300], '\n  ', str(other)[:300], '\n  ', str(warm)[:300], flush=True)
# The groups of all keys don't fit in 8 MB. In the order of the key they needn't, so only then is a scan saved. With more memory, grouping
# all keys in no order costs more than the second scan for the few rows that the join leaves.
c.execute(f"copy (select i sk, 'n' || i n, 'm' || i m from range(40) t(i)) to '{D}/forty.parquet'")
for t, less, memory in ('many', True, '8'), ('many-mixed', False, '8'), ('many', True, '2000'), ('many-mixed', False, '2000'):
    t = f"'{D}/{t}.parquet'"
    q = f"""select sk, count(*) from {t} l1, '{D}/forty.parquet' where l1.s = sk and n = 'n3' and m = 'm3' and l1.a > l1.b and exists (select * from {t} l2 where l2.k = l1.k and l2.s <> l1.s)
        and not exists (select * from {t} l3 where l3.k = l1.k and l3.s <> l1.s and l3.a > l3.b) group by sk"""
    want = sorted([str(v) for v in x] for x in c.execute(q).fetchall())
    (got, scans), (other, more) = ours(q, '--memory', memory, '--workers', '2'), ours(q, '--memory', memory, '--workers', '2', '--without', 'one-scan')
    if got == want == other and (scans < more) == less: ok += 1
    else: bad += 1; print('BAD', q, scans, more, str(got)[:300], str(want)[:300], str(other)[:300], flush=True)
print(seed, 'ok', ok, 'bad', bad, 'with a scan less', saved, 'and with it again', back, 'with rows', some)
sys.exit(bool(bad))
