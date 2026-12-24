# Left joins whose columns nothing reads, over groupings and other inputs without repeats and with them, and DISTINCT over
# both, against DuckDB. BIN SEED N
from place import TESTS
import sys, random, subprocess, duckdb, csv, io, os
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect()
D = f'{TESTS}/unused-joins'
if not os.path.exists(D):
    os.makedirs(D)
    c.execute(f"copy (select i id, nullif(i * 7 % 40, 3) k, i % 3 g, i % 11 v from range(300) t(i)) to '{D}/a.parquet'")
    c.execute(f"copy (select nullif(i % 37, 5) k, i % 4 g, i % 13 v, i % 5 w from range(200) t(i)) to '{D}/b.parquet'")
A, T = f"'{D}/a.parquet'", f"'{D}/b.parquet'"


def side():
    """An input with columns k, g and v, unique on k, on k and g, or on nothing."""
    return C([f"(select k, max(g) g, sum(v) v from {T} group by k)", f"(select k, g, count(*) v from {T} group by k, g)", f"(select distinct k, g, 1 v from {T})",
              f"(select distinct k, g, v from {T})", f"(select max(k) k, 1 g, 2 v from {T})", f"(select k + 1 k, g, v from (select k, max(g) g, max(v) v from {T} group by k))",
              f"(select k, g, v from (select *, row_number() over (partition by k order by v, g, w) n from {T}) where n {C(['= 1', '= 1', '<= 1', '= 2', '<= 2'])})",
              f"(select k, g, v from {T} qualify row_number() over (partition by k, g order by v, w) = 1)",
              f"(select k, g, v from {T} qualify rank() over (partition by k order by v) = 1)",
              f"(select k, max(g) g, max(v) v from {T} group by rollup(k))", f"(select k, g, 1 v from {T} intersect select k, g, 1 from {A})",
              f"(select k, g, count(*) v from {T} group by k, g having count(*) > 1)", f"(select k, max(g) g, 1 v from {T} group by k union all select 7, 1, 1)",
              f"(select x.k, x.g, x.v from (select k, max(g) g, max(v) v from {T} group by k) x left join (select k, max(v) v from {A} group by k) y on x.k = y.k)",
              f"(select x.k, x.g, x.v from (select k, max(g) g, max(v) v from {T} group by k) x left join {A} y on x.k = y.k)",
              f"(select k, max(g) g, max(v) v from {T} group by k order by k limit 20)"])


def on(n, l='a'):
    r = f'r{n}'
    return C([f'{r}.k = {l}.k', f'{r}.k = {l}.k', f'{r}.k = {l}.k and {r}.g = {l}.g', f'{r}.g = {l}.g and {r}.k = {l}.k and {r}.v > 2', f'{r}.k = {l}.k and {l}.g = 1',
              f'{r}.k is not distinct from {l}.k', f'{r}.k = {l}.k + 1', f'{r}.g = {l}.g', f'{r}.k + 0 = {l}.k', f'{r}.k > {l}.k and {r}.g = {l}.g', f'{r}.k = {r}.g', f'{r}.k = 7'])


def query():
    joins, n = '', C([1, 1, 2, 3])
    for i in range(n): joins += f" left join {side()} r{i} on {on(i, 'a' if i == 0 else C(['a', f'r{i - 1}']))}"
    if R.random() < .2: joins += f" {C(['', 'semi', 'left', 'anti'])} join {T} z on z.k = {C(['a', 'r0'])}.k"
    reads = C(['a.id, a.v', 'a.k, a.g', 'a.id', f'a.id, r{R.randrange(n)}.v', 'a.k', '1'])
    where = C(['', '', '', ' where a.v > 3', ' where r0.v is null', ' where a.g = 1 or a.v = 2', f' where a.k in (select k from {T} where w = 1) or a.v > 8'])
    q = f'select {reads} from {A} a{joins}{where}'
    how = R.random()
    if how < .3: return f'select count(*), sum(a.v), sum(a.id) from {A} a{joins}{where}'
    if how < .45: return f'select distinct * from ({q})'
    if how < .6: return f"select distinct {C(['k', 'k, g', 'v, k', 'g', 'k, g, v', 'k, 1'])} from {side()} s" + C(['', ' where g < 2'])
    if how < .7: return f"select distinct {C(['k, g', 'k'])} from (select r0.k, a.g from {A} a{joins})"
    return q


def ours(q):
    r = subprocess.run([B, '--no-init', q], capture_output=True, text=True)
    return r.stderr[-300:] if r.returncode else sorted(list(csv.reader(io.StringIO(r.stdout)))[1:])


ok = bad = 0
for _ in range(N):
    q = query()
    try: want = sorted(['NULL' if v is None else str(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: print('BAD query', q, e); bad += 1; continue
    got = ours(q)
    if got == want: ok += 1
    else: bad += 1; print('BAD', q, '\n  ', str(got)[:300], '\n  ', str(want)[:300], flush=True)
print(seed, 'ok', ok, 'bad', bad)
sys.exit(bool(bad))
