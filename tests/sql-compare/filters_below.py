"""filters_below.py BIN SEED N: conditions in WHERE over LATERAL queries and chains of FULL joins, on either side, on both, and on the columns that
USING unites, against DuckDB. Those that may go below the join do."""
import csv
import io
import random
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
folder = tempfile.TemporaryDirectory()
TABLES = {}
for i, (rows, keys) in enumerate([(0, 3), (40, 5), (400, 30), (3000, 900), (20000, 90)]):
    TABLES[i] = f"'{folder.name}/t{i}.parquet'"
    db.execute(f"""copy (select i id, case when hash(i, 1) % 9 = 0 then null else hash(i, 2) % {keys} end::int k, case when hash(i, 3) % 9 = 0 then null else 'u' || hash(i, 4) % 4 end s,
        case when hash(i, 5) % 9 = 0 then null else hash(i, 6) % 50 end::int v from range({rows}) r(i)) to {TABLES[i]}""")


def few(o):
    """A condition on table `o` alone."""
    k = R.randrange(40)
    return R.choice([f'{o}.k = {k % 5}', f'{o}.k < {k}', f'{o}.k is null', f'{o}.k is not null', f"{o}.s = 'u{k % 4}'", f'{o}.v > {k}', f'{o}.id < {k}', f'({o}.k = 1 or {o}.v = {k})', f"coalesce({o}.s, 'u1') = 'u1'",
        f'{o}.v + {o}.k > {k}', f'{o}.id in (select id from {TABLES[1]} where v > 9)', f'{o}.v > (select avg(v) from {TABLES[1]})'])


def lateral():
    o, i = TABLES[R.choice([0, 1, 1, 2, 2, 3])], TABLES[R.randrange(5)]
    on = R.choice(['b.k = a.k', 'b.k = a.k and b.id < a.id', 'b.k = a.k and b.v <= a.v', 'b.k = a.k and b.s = a.s', 'b.k + 1 = a.k', 'b.v > a.v + 40 and b.id < 300'])
    kind, sub = R.choice([('p, n', 'select max(v) p, count(*) n from {i} b where {on}'), ('p, n', 'select sum(b.v + a.v) p, min(b.id) n from {i} b where {on}'), ('p, n', 'select b.v p, b.id n from {i} b where {on} order by b.v desc nulls last, b.id limit 2'),
        ('p, n', 'select b.v p, count(*) n from {i} b where {on} group by b.v'), ('p, n', 'select b.v p, row_number() over (order by b.id) n from {i} b where {on} and b.id < 500')])
    sub = sub.format(i=i, on=on)
    tail = f'lateral ({sub}) x' if R.random() < 0.6 else ''
    source = f'{o} a, {tail}' if tail else f'{o} a left join lateral ({sub}) x on ' + R.choice(['true', 'x.p > 10'])
    names, conditions = ['a.id', 'a.k', 'x.p', 'x.n'], ['a', 'a', 'x']
    if R.random() < 0.3:
        source += f', lateral (select count(*) m from {TABLES[R.choice([1, 2])]} c where c.k = {R.choice(["a.k", "x.p", "x.n"])}) y'
        names.append('y.m')
    if R.random() < 0.2:
        source = source.replace(' a', f' a join {TABLES[1]} d on a.k = d.k', 1)
        names.append('d.id')
        conditions.append('d')
    where = [few(c) if c != 'x' else R.choice(['x.p > 20', 'x.p is null', 'x.n = 1', 'x.p > a.v', 'x.n is not null']) for c in R.choices(conditions, k=R.choice([1, 2, 2, 3]))]
    return f'select {", ".join(names)} from {source} where {" and ".join(where)}'


def full():
    n = R.choice([2, 2, 3])
    by = R.choice([['k'], ['k'], ['s'], ['k', 's']])
    names = 'abc'[:n]
    parts = []
    for o in names:
        t = TABLES[R.choice([0, 1, 2, 3])]
        parts.append(R.choice([f'(select {", ".join(by)}, count(*) {o}n, sum(v) {o}v from {t} group by all) {o}', f'(select {", ".join(by)}, id {o}n, v {o}v from {t} where id < 200) {o}']))
    one = R.choice(by)
    united = one
    if n == 2 and R.random() < 0.4:
        source = f'{parts[0]} full join {parts[1]} on ' + ' and '.join(f'a.{c} = b.{c}' for c in by) + R.choice(['', ' and an < bv'])
        united = R.choice([f'coalesce(a.{one}, b.{one})', f'coalesce(b.{one}, a.{one})'])
        out = [f'coalesce(a.{c}, b.{c})' for c in by]
    else:
        source = parts[0] + ''.join(f' full join {p} using ({", ".join(by)})' for p in parts[1:])
        out = by
    k = R.randrange(20)
    value = f"'u{k % 4}'" if one == 's' else str(k % 6)
    where = R.sample([f'{united} = {value}', f'{united} in ({value}, {value})', f'{united} < {value}', f'{united} is null', f'({united} = {value} or {united} is null)', f'({united} = {value} or an > 2)', 'an > 1', 'bv is null', 'an is null', 'an < bn',
        f'{united} is not null'], R.choice([1, 1, 2]))
    return f'select {", ".join(out)}, {", ".join(f"{o}n, {o}v" for o in names)} from {source} where {" and ".join(where)}'


def plain(v):
    if v is None or v == '': return 'NULL'
    try: return repr(round(float(v), 6))
    except (TypeError, ValueError): return str(v)


def run(case):
    q, want = case
    r = subprocess.run([BIN, '--no-init', '--mode', 'csv', q], capture_output=True, text=True, timeout=120)
    got = sorted([plain(v) for v in row] for row in list(csv.reader(io.StringIO(r.stdout)))[1:])
    if r.returncode == 0 and got == want: return 0
    print('DIFFERENT', q, r.stderr[:300], got[:3], want[:3], len(got), len(want), flush=True)
    return 1


cases, skipped = [], 0
while len(cases) < N:
    q = R.choice([lateral, full])()
    try: cases.append((q, sorted([plain(v) for v in row] for row in db.execute(q).fetchall())))
    except duckdb.Error as e:
        skipped += 1
        if skipped > N: sys.exit(f'DuckDB refuses most: {q} {e}')
with ThreadPoolExecutor(4) as pool: bad = sum(pool.map(run, cases))
print(f'{N} queries, seed {seed}, {sum(1 for _, w in cases if w)} with rows, {skipped} refused by DuckDB, {bad} different')
sys.exit(bad > 0)
