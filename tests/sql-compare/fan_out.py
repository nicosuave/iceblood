"""fan_out.py BIN SEED N: scans whose joins give many rows for each, alone and as branches of UNION ALL, against DuckDB.

Batches with many matches go to other workers with their registers and strings, see exec/parcels.blood. So the columns that pass a join are
of all kinds: computed and stored texts, wide numbers, nulls, lists. Run it with a build of tiny.sh too, where two matches a row are many."""
import csv
import io
import math
import os
import random
import subprocess
import sys

import duckdb
from place import TESTS

binary, seed, count = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rng = random.Random(seed)
con = duckdb.connect()
folder = f'{TESTS}/fan_out'
os.makedirs(folder, exist_ok=True)
for name, rows, keys in [('a', 12_000, 60), ('b', 30_000, 900), ('few', 500, 60), ('some', 4_000, 900), ('one', 3_000, 3_000)]:
    if os.path.exists(f'{folder}/{name}.parquet'): continue
    con.execute(f"""copy (select i, {'i' if name == 'one' else f'nullif(hash(i) % {keys}, 7)'}::int k, (hash(i, 1) % 50)::bigint n, 't' || hash(i, 2) % 700 s,
        case when hash(i, 3) % 9 = 0 then null else 'some longer text ' || hash(i, 4) % 90 end u, (hash(i, 5) % 1000)::decimal(9, 2) / 8 d,
        ((hash(i, 6) >> 2)::hugeint * (hash(i, 7) % 5000000))::decimal(26, 0) w, case when hash(i, 8) % 5 > 0 then [i % 3, null, i % 5] end l,
        (hash(i, 9) % 100)::double / 7 r
        from range({rows}) r(i)) to '{folder}/{name}.{os.getpid()}' (format parquet, row_group_size 5000)""")
    os.replace(f'{folder}/{name}.{os.getpid()}', f'{folder}/{name}.parquet')
# Of the probing side x, computed before its join.
EARLY = ['x.n', 'x.s', 'x.u', 'x.w', 'x.w * 3', 'x.d', 'lower(x.u)', "x.s || '-' || x.n", 'x.l[1]', 'x.r', 'nullif(x.n, 3)', "case when x.n % 2 = 0 then x.s else 'odd' end", 'x.n + 1', 'length(x.u)', 'x.i % 40']
VALUES = ['count(*)', 'count({})', 'min({})', 'max({})', 'count(distinct {})', 'min({})']
KEYS = [['p0'], ['p1'], ['y.s'], ['p0', 'y.n'], ["p0::varchar || y.s"], ['y.n % 7'], []]


def number(v):
    try: return float(v)
    except ValueError: return v


def same(a, b): return a == b or isinstance(a, float) and isinstance(b, float) and math.isclose(a, b, rel_tol=1e-9)


def branch(early):
    probe, build = rng.choice([('a', 'few'), ('b', 'few'), ('b', 'some'), ('a', 'some'), ('b', 'few')])
    named = ', '.join(f'{e} p{i}' for i, e in enumerate(early))
    where = rng.choice(['', '', ' where x.n % 3 > 0', ' where x.i > 4000', " where x.s > 't3'"])
    on = rng.choice(['x.k = y.k', 'x.k = y.k', 'x.k = y.k', 'x.k = y.k and x.pos < y.i', 'x.k = y.k and x.n0 > y.n', 'x.k = y.k and x.n0 between y.n and y.n + 20', 'x.k = y.k and x.n0 + y.n <> 9', 'x.k % 50 = y.k'])
    more = rng.choice(['', '', f" join '{folder}/one.parquet' o on o.i = y.i", f" left join '{folder}/one.parquet' o on o.i = x.pos", f" join '{folder}/few.parquet' o on o.k = y.n"])
    q = f"(select x.k, x.i pos, x.n n0, {named} from '{folder}/{probe}.parquet' x{where}) x {rng.choice(['join', 'join', 'left join'])} (select * from '{folder}/{build}.parquet' where s like 't%' and i * 2 >= 0) y on {on}{more}"
    return q


bad = 0
for _ in range(count):
    early = rng.sample(EARLY, rng.randint(2, 5))
    keys = [k for k in rng.choice(KEYS)]
    args = [f'p{i}' for i in range(len(early))] + ['y.n', 'y.s', 'y.u', 'y.w', 'y.i']
    values = [rng.choice(VALUES).format(rng.choice(args)) for _ in range(rng.randint(1, 4))]
    columns = sorted({w for w in ['p0', 'p1', *args]})
    sides = [f"select {', '.join(f'{c} {c.replace(chr(46), chr(95))}' for c in columns)} from {branch(early)}" for _ in range(rng.choice([1, 1, 2, 3]))]
    flat = lambda e: e.replace('y.', 'y_')
    named = ', '.join(f'{flat(v)} v{i}' for i, v in enumerate(values))
    totals = ', '.join(f'min(v{i}), max(v{i}), count(v{i})' for i in range(len(values)))
    if rng.random() < 0.15: q = f"select count(*), {', '.join(f'min({flat(c)}), max({flat(c)}), count({flat(c)})' for c in columns)} from (select distinct * from ({' union all '.join(sides)}) z) z"
    else:
        by = f" group by {', '.join(str(i + 1) for i in range(len(keys)))}" if keys else ''
        q = f"select count(*), {totals} from (select {''.join(flat(k) + ', ' for k in keys)}{named} from ({' union all '.join(sides)}) z{by}) x"
    options = ['--no-init', '--workers', rng.choice(['2', '4', '9']), *rng.choice([[], [], [], ['--memory', '100']])]
    want = [number('NULL' if v is None else str(v)) for v in con.execute(q).fetchone()]
    r = subprocess.run([binary, *options, q], capture_output=True, text=True, timeout=60)
    got = [number(v) for v in list(csv.reader(io.StringIO(r.stdout)))[1]] if r.returncode == 0 else []
    if len(got) != len(want) or not all(map(same, got, want)):
        bad += 1
        print('BAD', options, q, r.stderr[-300:], [(a, b) for a, b in zip(got, want) if not same(a, b)][:3], flush=True)
print(f'{seed}: {count - bad} equal, {bad} different')
