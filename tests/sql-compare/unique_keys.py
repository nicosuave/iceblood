# Groupings by a column with another value in every row, or nearly: tables sorted by it, in files whose row groups enclose each other, with a
# value twice or a null, joined to groupings and to other tables, against DuckDB and `--without unique-keys`. Prints how many grouped nothing.
# BIN SEED N
from place import TESTS
import sys, random, subprocess, duckdb, csv, io, os
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect()
D = f'{TESTS}/unique-keys'
n = 300000
if not os.path.exists(D):
    os.makedirs(D)
    of = "(hash(k) % 7)::bigint a, nullif(hash(k + 1) % 9, 3)::bigint b, (hash(k + 2) % 90)::decimal(9, 2) m, (hash(k + 3) % 9)::double x, 'n' || hash(k + 4) % 5 t"
    for name, key in dict(sorted='i', gaps='i * 7 + i % 3', twice=f'case when i = {n - 9} then 1000 else i end', late=f'case when i = 5 then {n - 2} else i end', holes='nullif(i, 77)', two_holes='case when i in (77, 200000) then null else i end').items():
        c.execute(f"copy (select k, {of} from (select ({key})::bigint k from range({n}) r(i))) to '{D}/{name}.parquet' (row_group_size 20480)")
    # Runs that enclose others: a block in three is written with one from further on.
    c.execute(f"copy (select k, {of} from (select i k from range({n}) r(i) order by (i // 10240) % 3 = 1, i)) to '{D}/enclosed.parquet' (row_group_size 20480)")
    c.execute(f"copy (select k, {of} from (select i k from range({n}) r(i) order by hash(i))) to '{D}/mixed.parquet' (row_group_size 20480)")
    c.execute(f"copy (select nullif((hash(i) % {n + 999})::bigint, 12) f, (hash(i + 1) % 5)::bigint v, i % 4 w, 'o' || i % 6 u from range(400000) r(i)) to '{D}/facts.parquet' (row_group_size 40960)")
TABLES = ['sorted', 'gaps', 'twice', 'late', 'holes', 'two_holes', 'enclosed', 'mixed']


def query():
    rows = f"select * from '{D}/{C(TABLES)}.parquet'{C(['', '', ' where a < 5', ' where k > 1000'])}"
    # Read or grouped first, as the smaller side of a join is.
    first = C(['', f'with s as materialized ({rows}), ', f'with s as materialized ({rows}), ', f'with s as (select k, max(a) a, min(b) b, max(m) m, min(x) x, min(t) t from ({rows}) group by k), '])
    t = 's l' if first else f'({rows}) l'
    again = ', (select sum(k + b) z, max(x) y from s where a > 1)' if first else ''
    facts = f"'{D}/facts.parquet'"
    kind = C(['left join', 'left join', 'join'])
    low = C(['', '', ' where v < 3', " where u not like '%3%'"])
    form = R.randrange(4)
    if form == 0:
        e = C(['f', 'f', 'v', '*', 'distinct v'])
        inner = f"select k, count({e.replace('*', 'w')}) n{C([', min(v) lo', ', max(w) lo', ', sum(v) lo'])} from {t} {kind} (select * from {facts}{low}) o on k = f group by k"
    elif form == 1:
        s = f"(select f, count(*) n, {C(['min(v)', 'max(w)'])} lo from {facts}{low} group by f)"
        inner = f"select k, {C(['max', 'min', 'sum', 'any_value'])}(n) n, {C(['count(lo)', 'min(lo)', 'max(a)', 'count(b)'])} lo from {t} {kind} {s} o on k = f group by k"
    elif form == 2:
        inner = f"select k, {C(['count(*)', 'count(b)', 'sum(a)', 'min(b)'])} n, {C(['max(m)', 'min(t)', 'sum(b)', 'max(x)'])} lo from {t} where {C(['', 'not '])}exists (select * from {facts} where f = k{C(['', ' and v = 2'])}) group by k"
    else:
        s = f"(select k k2, a a2, b b2 from '{D}/{C(TABLES)}.parquet')"
        inner = f"select l.k, {C(['count(b2)', 'max(b2)', 'count(*)', 'sum(a2)'])} n, {C(['min(b)', 'count(a)', 'max(t)'])} lo from {t} {kind} {s} o on k = k2{C(['', ' and a2 > 1'])} group by l.k"
    if R.random() < .2: inner += ' having ' + C(['count(*) > 1', 'count(*) = 1', 'max(a) > 2'])
    return (first or 'with ') + C([f'g as ({inner}) select n, count(*) c, min(lo) l, max(lo) h, sum(k) k{', max(z), min(y)' if again else ''} from g{again} group by n', f'g as ({inner}) select n, lo, k{', z, y' if again else ''} from g{again} where k % 997 = 3 or k is null',
              f'g as ({inner}) select count(*) c, count(k) d, count(n) n, min(lo) l from g', f'g as ({inner}) select k, n, lo from g order by n desc nulls last, k nulls last limit 20'])


def ours(q, *flags):
    r = subprocess.run([B, '--no-init', '--stats', *flags, q], capture_output=True, text=True)
    if r.returncode: return r.stderr[-300:], False
    return sorted(list(csv.reader(io.StringIO(r.stdout)))[1:]), 'each row is a group of its own' in r.stderr


ok = bad = alone = 0
for _ in range(N):
    q = query()
    want = sorted(['NULL' if v is None else str(v) for v in x] for x in c.execute(q).fetchall())
    (got, some), (other, _) = ours(q), ours(q, '--without', 'unique-keys')
    alone += some
    if got == want == other: ok += 1
    else: bad += 1; print('BAD', q, '\n  ', str(got)[:300], '\n  ', str(want)[:300], '\n  ', str(other)[:300], flush=True)
print(seed, 'ok', ok, 'bad', bad, 'grouped nothing', alone)
sys.exit(bool(bad))
