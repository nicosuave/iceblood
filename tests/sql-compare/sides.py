# sides.py BIN SEED N: random queries for the concurrent aggregates of pkg/engine/together.blood, checked against DuckDB with
# and without `--without together`, over the tables of mk.py. UNION ALL branches over joins (TPC-DS Q5, Q33, Q60, Q80) and over
# joined aggregates (Q77), cross-joined aggregates (Q61), aggregates and CTEs connected by join keys (Q4, Q31, Q58), aggregates
# outer-joined to a table, a list of values or each other, scalar subqueries, and UNION ALL branches that are joins without a
# grouping (Q5, Q75, Q76), for pkg/engine/branches.blood.
from place import TESTS
import csv, io, random, re, subprocess, sys, threading, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
TABLES = ['t1', 't2', 't3', 't5']
for t in TABLES: db.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
NUMBERS = ['count(*)', 'sum(a.m)', 'min(a.id)', 'max(b.id)', 'count(b.g)', 'sum(0)', 'sum(a.id)', 'count(distinct a.g)', 'max(a.m)', 'sum(1)']


def side(kinds, keys, number):
    """One side: a grouping of a join, now and then of another union, of a window's rows or of no table at all."""
    t, u, w = R.choice(TABLES), R.choice(TABLES), R.choice(TABLES)
    how = R.choice(['join', 'join', 'join', 'left join', 'semi'])
    first = t
    if R.random() < 0.2: first = f'(select id, g, k, m, s from {t} union all select id, g, k, m, s from {w})'
    if how == 'semi': src = f'{first} a join {u} b on a.{R.choice("kg")} = b.id where a.g in (select g from {w} where id < {R.randrange(1, 60)})'
    else: src = f'{first} a {how} {u} b on a.{R.choice(["k", "g", "id"])} = b.id where true'
    if R.random() < 0.4: src = src.replace(' where', f' {R.choice(["join", "left join"])} {w} c on c.id = {R.choice("ab")}.g where', 1)
    if R.random() < 0.6: src += R.choice([f' and a.id % {R.randrange(2, 5)} = 0', f' and b.g > {R.randrange(4)}', f' and a.id < {R.randrange(1, 60)}', ' and a.id < 0', f' and b.id = {R.randrange(1, 40)}'])
    key = {0: '', 1: 'a.g % 5', 2: 'b.s'}[keys]
    aggs = ', '.join(f'{k} v{i}' for i, k in enumerate(kinds(i) for i in range(3)))
    out = f"select {number} n, {(key + ' y, ') if key else ''}{aggs} from {src}" + (f' group by {key}' if key else '')
    if key and R.random() < 0.3: out += f' having count(*) > {R.randrange(3)}'
    return out


def pair(number, keys):
    """One side that joins two groupings: what was sold with what came back."""
    key = {1: 'a.g % 5', 2: 'b.s'}[keys]
    def one():
        t, u = R.choice(TABLES), R.choice(TABLES)
        few = R.choice(['', f' where a.id < {R.randrange(1, 60)}', f' where b.g > {R.randrange(4)}', ' where a.id < 0'])
        return f"select {key} y, {R.choice(NUMBERS)} v, {R.choice(NUMBERS)} w from {t} a join {u} b on a.{R.choice(['k', 'g', 'id'])} = b.id{few} group by {key}"
    how = R.choice(['join', 'left join', 'left join', 'semi join', 'anti join', 'full join'])
    out = 'l.y, l.v v0, l.w v1, l.v v2' if how in ('semi join', 'anti join') else 'l.y, l.v v0, r.v v1, coalesce(l.w, 0) - coalesce(r.w, 0) v2'
    return f'select {number} n, {out} from ({one()}) l {how} ({one()}) r on l.y = r.y' + R.choice(['', '', ' where l.v > 3'])


def share():
    """Cross-joined aggregates, now and then with a predicate over both."""
    n = R.randrange(2, 4)
    keys = [R.choice([0, 0, 1]) for _ in range(n)] if R.random() < 0.4 else [0] * n
    parts = ', '.join(f'({side(lambda i: R.choice(NUMBERS), k, i)}) p{i}' for i, k in enumerate(keys))
    out = f'select {", ".join(f"p{i}.v0, p{i}.v1, p{i}.v2" for i in range(n))} from {parts}'
    return out + R.choice(['', '', ' where p0.v0 <= p1.v0', ' where p0.v1 = p1.v1', ' where p1.v2 > 3', ' where p0.v0 + p1.v0 > 10'])


def tied():
    """Aggregates joined on their group keys, inline or as CTEs with one or more readers, sometimes one over another."""
    n, keys = R.randrange(2, 4), R.choice([1, 2])
    parts = [side(lambda i: R.choice(NUMBERS), keys, i) for i in range(n)]
    if R.random() < 0.3: return f'select p0.*, p1.v0, p1.v1 from ({parts[0]}) p0 {R.choice(["join", "left join"])} ({parts[1]}) p1 on p0.y = p1.y' + R.choice(['', ' where p0.v0 > 2'])
    if R.random() < 0.3: parts[1] = f'select 1 n, y, sum(v0) v0, max(v1) v1, count(*) v2 from w0 group by y'
    named = 'with ' + ', '.join(f'w{i} as ({p})' for i, p in enumerate(parts))
    reads = list(range(n)) + [R.randrange(n) for _ in range(R.randrange(3))]
    out = f'{named} select r0.y, {", ".join(f"r{k}.v{R.randrange(3)} c{k}" for k in range(len(reads)))} from w{reads[0]} r0'
    for k, w in enumerate(reads[1:], 1): out += f' {R.choice(["join", "join", "left join"])} w{w} r{k} on r{k - 1}.y = r{k}.y' + R.choice(['', '', f' and r{k}.v0 > 1'])
    return out + R.choice(['', '', ' where r0.v1 > 2', ' where r0.y in (select y from w1)'])


def hung():
    """Aggregates outer-joined to a table, a CTE of values, or each other, by number, date or window."""
    n = R.randrange(2, 5)
    how = lambda: R.choice(['left join', 'left join', 'full join', 'join'])
    if R.random() < 0.35:  # Windows: every aggregate joins its table to the windows by range.
        ks = ', '.join(f'({i})' for i in range(R.randrange(1, 7)))
        few = lambda: R.choice(['', f' where a.g = {R.randrange(4)}', ' where a.id < 0', f' where a.k > {R.randrange(9)}'])
        named = [f"b as (select i, date '2023-11-01' + i * {R.randrange(1, 9)} s, date '2023-11-04' + i * 5 e from (values {ks}) t(i))"]
        named += [f'w{i} as (select b.i y, {R.choice(NUMBERS).replace("b.", "a.")} v from b {R.choice(["join", "join", "left join"])} {R.choice(TABLES)} a on a.d >= b.s and a.d < b.e{few()} group by 1)' for i in range(n)]
        first = 'b.i'
        body = 'b'
    else:
        t, u = R.choice(TABLES), R.choice(TABLES)
        key = R.choice(['a.g', 'a.k', 'a.id', 'a.d', 'cast(a.ts as date)', "date_trunc('month', a.ts)"])
        few = lambda: R.choice(['', f' where a.g = {R.randrange(4)}', ' where a.id < 0', f' where b.g > {R.randrange(4)}', f' where a.id < {R.randrange(1, 60)}'])
        named = [f'w{i} as (select {key} y, {R.choice(NUMBERS)} v from {R.choice(TABLES)} a join {R.choice(TABLES)} b on a.{R.choice(["k", "g", "id"])} = b.id{few()} group by 1)' for i in range(n)]
        if R.random() < 0.5: body, first = f'{t} b', key.replace('a.', 'b.')
        else: named.insert(0, f'x as (select distinct {key} y from {u} a)'); body, first = 'x', 'x.y'
        if t in ('t3', 't5') and body[0] == 't': body = f'(from {t} limit 0) b' if R.random() < 0.1 else f'(from {t} where id < 90) b'
    for i in range(n): body += f' {how()} w{i} on w{i}.y = {first if i == 0 or R.random() < 0.7 else f"w{i - 1}.y"}'
    return f'with {", ".join(named)} select {first} y, {", ".join(f"w{i}.v v{i}" for i in range(n))} from {body}' + R.choice(['', '', f' where w0.v > {R.randrange(4)}', ' where w1.v is null'])


def scalars():
    """Scalar subqueries in the output, in a filter, one over another, or correlated with the outer row."""
    one = lambda: f'(select {R.choice(NUMBERS)} from {R.choice(TABLES)} a join {R.choice(TABLES)} b on a.{R.choice(["k", "g", "id"])} = b.id' + R.choice([')', f' where a.g = {R.randrange(4)})', ' where a.id < 0)', f' where a.id < {one()})' if R.random() < 0.3 else ')'])
    out = ', '.join(f'{one()} v{i}' for i in range(R.randrange(1, 5)))
    if R.random() < 0.4: return f'select {out}'
    if R.random() < 0.3: out += f', (select {R.choice(NUMBERS).replace("b.", "a.")} from {R.choice(TABLES)} a where a.g = o.g) c'
    return f'select o.id, {out} from {R.choice(["t1", "t2"])} o where o.id < 30' + R.choice(['', f' and o.k > {one()}', f' and {one()} is not null'])


def joins(number, depth=0):
    """One branch of rows of a join, most often of a few rows with a left joined table: what was sold with what came back."""
    t, u, w = R.choice(TABLES), R.choice(TABLES), R.choice(TABLES)
    if depth == 0 and R.random() < 0.15: return f'select n, y, g, v from ({joins(number, 1)} union all {joins(number, 1)}) i' + R.choice(['', ' where g > 1'])
    if R.random() < 0.15: return f'select {number} n, a.k y, a.g, a.id v from {t} a' + R.choice(['', f' where a.id < {R.randrange(1, 60)}'])
    few = R.choice([f' and a.id < {R.randrange(1, 60)}', f' and a.id < {R.randrange(1, 60)}', f' and a.id % {R.randrange(2, 7)} = 0', ' and a.id < 0', ''])
    how = R.choice(['left join', 'left join', 'left join', 'join', 'semi join', 'anti join', 'full join'])
    on = f'a.{R.choice(["k", "g", "id", "id"])} = b.{R.choice(["id", "id", "k"])}' + R.choice(['', '', ' and a.g = b.g', ' and b.g > 1'])
    both = how not in ('semi join', 'anti join')
    src = f'{t} a {how} {u} b on {on}'
    if R.random() < 0.6: src += f' {R.choice(["join", "join", "left join"])} {w} c on c.id = a.{R.choice("gk")}' + R.choice(['', ' and c.id < 9'])
    v = R.choice(['a.id - coalesce(b.id, 0)', 'coalesce(b.g, a.g)', 'b.id', 'a.id']) if both else 'a.id'
    return f'select {number} n, a.k y, {R.choice(["a.g", "b.g"]) if both else "a.g"} g, {v} v from {src} where true{few}' + (R.choice(['', '', ' and b.id is null', ' and b.g > 0']) if both else '')


def branches():
    """UNION ALL of joins that aren't grouped, by itself, below a grouping or joined to others (TPC-DS Q5, Q75, Q76)."""
    body = lambda: ' union all '.join(joins(n) for n in range(R.randrange(2, 5)))
    shape = R.random()
    if shape < 0.2: return f'select count(*), sum(v), min(y), max(g), count(distinct v) from ({body()}) q'
    if shape < 0.4: return f'select n, g, count(*), sum(v), max(y) from ({body()}) q group by n, g'
    if shape < 0.5: return f'select y, count(*), sum(v) from (select distinct n, y, g, v from ({body()}) i) q group by y'
    over = lambda: f'({body()}) q join {R.choice(["t1", "t2"])} z on z.id = q.{R.choice("yg")}' + R.choice(['', f' where z.g = {R.randrange(4)}', f' where z.id < {R.randrange(1, 40)}', f' where z.g > 1 and q.n <> 1'])
    if shape < 0.7: return f'select z.g, count(*), sum(q.v), min(q.n) from {over()} group by z.g'
    return ' union all '.join(f'select {i} i, z.g, count(*) c, sum(q.v) v from {over()} group by z.g' for i in range(R.randrange(2, 4)))


def query():
    if R.random() < 0.3: return branches()
    shape = R.random()
    if shape < 0.3: return hung()
    if shape < 0.4: return scalars()
    shape = R.random()
    if shape < 0.15: return share()
    if shape < 0.45: return tied()
    keys = R.choice([0, 1, 1, 1, 2, 2])
    # All sides give numbers in the same columns, but not from the same aggregate.
    body = ' union all '.join(pair(n, keys) if keys and R.random() < 0.25 else side(lambda i: R.choice(NUMBERS), keys, n) for n in range(R.randrange(2, 5)))
    y = 'y, ' if keys else ''
    shape = R.random()
    if shape < 0.4: return body
    if shape < 0.7: return f'select {y}sum(v0), count(v1), max(v2) from ({body}) q' + (' group by y' if keys else '')
    if shape < 0.85 and keys: return f'select n, y, sum(v0), sum(v1) from ({body}) q group by rollup (n, y)'
    return f'select q.n, {y}v0, v1, z.s from ({body}) q left join t1 z on z.id = q.v0'


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


ok = bad = skipped = empty = 0
for _ in range(N):
    q = query()
    late = threading.Timer(0.5, db.interrupt)
    late.start()
    try: want = sorted([plain(v) for v in x] for x in db.execute(q).fetchall())
    except duckdb.InterruptException: skipped += 1; continue
    except duckdb.Error as e: skipped += 1; print('DuckDB refuses', q, str(e)[:200]); continue
    finally: late.cancel()
    empty += not want
    for more in ([], ['--without', 'together']):
        p = subprocess.run([BIN, *more, '--folder', f'{TESTS}/fuzz/lake', q], capture_output=True, text=True)
        got = sorted([plain(v) for v in x] for x in list(csv.reader(io.StringIO(p.stdout)))[1:])
        if p.returncode or got != want:
            bad += 1
            print('BAD', more, q, p.stderr[-200:], got[:5], want[:5], flush=True)
        else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'without rows', empty)
sys.exit(bad > 0)
