# Outer joins below filters and joins that reject nulls of either side, both or neither, against DuckDB. BIN SEED N
from place import TESTS
import sys, random, subprocess, duckdb, csv, io
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect()
for t in ('t1', 't2', 't3', 't4', 't5'): c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
KEYS = ['id', 'k', 'g', 'd']


def table(): return f"(select id, k, g, d, s, m from {C(['t1', 't2', 't3', 't1', 't2'])} where {C(['true', 'id < 60', 'g < 3', 'id % 3 = 1', 'k is not null', 'id < 0'])} order by id limit {C([5, 40, 150])})"


def cond(a, b):
    """A filter over the columns of a and b, which may be null as a whole."""
    x, y = C([(a, b), (b, a)])
    return C([f'{x}.id < 50', f'{x}.g = 1', f'{x}.s is not null', f'{x}.k is null', f'{x}.id is null', f'coalesce({x}.k, 3) = 3', f'coalesce({x}.k, {y}.k) > 2',
              f'{x}.id < {y}.id + 9', f'({x}.g = 1 or {y}.g = 2)', f'({x}.g = 1 or {x}.k > 4)', f'({x}.id is null or {y}.id is null)', f'not ({x}.g = 1)',
              f'{x}.k is distinct from {y}.k', f'{x}.k is not distinct from {y}.k', f'case when {x}.id > 9 then {y}.g > 0 end', f'{x}.m + {y}.m > 20', f"{x}.s in ('a', 'b', 'c')"])


def source(names):
    """A tree of outer and inner joins, and the names of its tables."""
    a, b = f'q{len(names)}', f'q{len(names) + 1}'; names += [a, b]
    on = f"{a}.{(k := C(KEYS))} = {b}.{k if R.random() < .7 else C(KEYS[:3]) if k != 'd' else 'd'}" + C(['', '', f' and {a}.g < 3', f' and {b}.m > 5', f' and {a}.m < {b}.m', f' and {a}.s = {b}.s'])
    s = f"{table()} {a} {C(['full', 'full', 'full', 'left', 'right'])} join {table()} {b} on {on}"
    while R.random() < .4:
        x, n = C(names), f'q{len(names)}'; k = C(KEYS)
        s += f" {C(['join', 'join', 'left join', 'full join', 'right join'])} {table()} {n} on {n}.{k} = {x}.{k}" + C(['', '', f' and {cond(n, x)}'])
        names.append(n)
    return s


def query():
    names = []; s = source(names)
    where = [cond(*R.sample(names, 2)) for _ in range(C([0, 1, 1, 2]))]
    if R.random() < .25: x = C(names); k = C(KEYS); where.append(f"{x}.{k} {C(['in', 'in', 'not in'])} (select {k} from t1 where id < 9 and {k} is not null)")
    if R.random() < .15: x = C(names); where.append(f"{C(['', 'not '])}exists (select 1 from t2 e where e.k = {x}.k and e.id < 20)")
    cols = ', '.join(f'{n}.{x} {n}{x}' for n in names for x in ('id', 'k'))
    q = f"select {cols} from {s}" + (f" where {' and '.join(where)}" if where else '')
    if R.random() < .3: q = f"select z.*, o.id from ({q}) z {C(['join', 'left join', 'full join'])} t1 o on o.id = z.{C(names)}{C(['id', 'k'])}" + C(['', ' where o.g = 1', f' where z.{C(names)}id > 3'])
    elif R.random() < .3: q = f"select o.id, z.* from t1 o {C(['left join', 'join', 'full join'])} ({q}) z on o.id = z.{C(names)}{C(['id', 'k'])} and o.id < 20"
    return q


def norm(v): return 'NULL' if v is None else str(v)


ok = bad = refused = 0
for _ in range(N):
    q = query()
    try: want = sorted([norm(v) for v in x] for x in c.execute(f'from ({q}) limit 200001').fetchall())
    except duckdb.Error as e: refused += 1; print(str(e)[:200], q); continue
    if len(want) > 200000: continue
    r = subprocess.run([B, '--no-init', '--folder', f'{TESTS}/fuzz/lake', q], capture_output=True, text=True)
    got = sorted(list(csv.reader(io.StringIO(r.stdout)))[1:])
    if r.returncode or got != want: bad += 1; print('BAD', q, r.stderr[-300:] if r.returncode else ([x for x in got if x not in want][:2], [x for x in want if x not in got][:2], len(got), len(want)), flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'duckdb refused', refused)
sys.exit(bool(bad))
