# chains.py BIN SEED N: random chains of two to four steps that give more rows than they got (joins of every kind by <, BETWEEN, few keys,
# ASOF, cross joins, unnest) and of EXISTS, SEMI and ANTI joins, against DuckDB. The first makes far over the 65,536 pairs of a batch that a
# join gathers before it passes them on, and sometimes over the million from which workers share a batch, so what follows runs while it still
# has some to make. Each query runs with several numbers of workers, little memory and shortcuts off. SMALL=1 takes tables of a few rows, for
# builds whose limits are a few pairs (MAX_PAIRS, HEAVY_PAIRS and SHARED_PAIRS in pkg/exec/worker.blood, PARCEL_* in parcels.blood); N can be
# in the thousands then. Needs duckdb.
import os, random, re, shutil, subprocess, sys, tempfile, threading
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
SMALL = os.environ.get('SMALL') == '1'
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-chains-')
D = duckdb.connect(config={'temp_directory': T + '/spill', 'max_temp_directory_size': '4GB'})
SESSIONS = [[], ['--workers', '1'], ['--workers', '4', '--memory', '40'], ['--workers', '3', '--without', 'range-joins,semi,share'], ['--payload', 'early'], ['--payload', 'late', '--workers', '2']]
SPREAD = 40 if SMALL else 6000
files = 0


def column(n):
    v = f"(i * {C([1, 31, 7919])} + {R.randrange(99)}) % {max(1, n)} * {max(1, SPREAD // max(1, n))}{C(['::int', '::int', '::bigint', '::double', '::decimal(12,2)'])}"
    return f'case when i % 7 = 3 then null else {v} end' if R.random() < .2 else f'({v})'


def table(n, keys):
    """`n` rows: x and y over about 0 to SPREAD, sometimes null, and k of few values. Some are Parquet files."""
    global files
    q = f'(select {column(n)} x, {column(n)} y, (i * 13 % {keys})::int k from range({n}) t(i))'
    if R.random() < .6: return q
    files += 1
    D.execute(f"copy {q} to '{T}/{files}.parquet' (row_group_size {C([2048, 122880])})")
    return f"'{T}/{files}.parquet'"


def step(j, factor, left):
    """The FROM item number `j`, which gives about `factor` rows for each it gets, a condition instead, and whether its columns can be read."""
    a, me = C(left), f't{j}'
    p, q = f'{a}.{C("xy")}', C('xy')
    how = C(['', '', 'left ', 'left ', 'right ', 'full '])
    kind = C(['less', 'less', 'less', 'between', 'key', 'key', 'key less', 'cross', 'unnest', 'asof', 'exists', 'exists', 'exists', 'some'])
    whole = max(1, round(factor))
    keys = C([1, 2, 5])
    if kind == 'less': return f'{how}join {table(2 * whole, 5)} {me} on {me}.{q} {C(["<", "<=", ">", ">="])} {p}', '', True
    if kind == 'between': return f'{how}join {table(min(8000, 20 * whole), 5)} {me} on {me}.{q} between {p} - {SPREAD // 40} and {p} + {SPREAD // 40}', '', True
    if kind == 'key': return f'{how}join {table(whole * keys, keys)} {me} on {me}.k = {a}.k', '', True
    if kind == 'key less': return f'{how}join {table(whole * keys * 2, keys)} {me} on {me}.k = {a}.k and {me}.{q} {C(["<", ">=", "<>"])} {p}', '', True
    if kind == 'cross': return f'cross join {table(whole, 5)} {me}', '', True
    if kind == 'unnest': return f'cross join lateral (select u x, {a}.k + u y, u % 5 k from unnest(range({whole}{C(["", f" + {a}.k"])})) v(u)) {me}', '', True
    few = C([1, 3, 12] if SMALL else [3, 40, 900])
    if kind == 'asof': return f'asof {C(["", "left "])}join {table(C([5, 40]) if SMALL else C([50, 3000]), 5)} {me} on {me}.k = {a}.k and {me}.{q} {C(["<", "<="])} {p}', '', True
    b = C(left)
    if kind == 'some': return f"{C(['semi', 'anti'])} join {table(few, 5)} {me} on {me}.{q} {C(['<', '>='])} {p}{C(['', f' and {me}.y > {b}.y', f' and {me}.k = {b}.k'])}", '', False
    found = f"exists (select 1 from {table(few, 5)} {me} where {me}.{q} {C(['<', '>='])} {p}{C(['', f' and {me}.y > {b}.y', f' and {me}.k = {b}.k'])})"
    return '', C([found, found, 'not ' + found, f'({found} or {a}.k = 1)']), False


def query():
    n = R.randrange(1, 30) if SMALL else C([300, 2048, 3000, 5000])
    text, left, tests, budget = f'{table(n, 5)} t0', ['t0'], [], 3000 / n if SMALL else 16_000_000 / n
    # Conditions on the first table run below its joins.
    if R.random() < .4: tests.append(step(9, 1, ['t0'])[1])
    for j in range(1, C([3, 3, 4, 5])):
        # Often over 1,048,576 pairs for a batch of 2,048 rows, in the first join or one after it.
        factor = min(budget, C([1, 2, 5, 9] if SMALL else [200, 800, 1500, 4000] if j == 1 else [1, 3, 12, 800]))
        item, test, adds = step(j, factor, left)
        if test: tests.append(test)
        else:
            text += '\n  ' + item
            if adds: budget = max(1, budget / max(1, factor))
        if adds: left.append(f't{j}')
    sums = ', '.join(f'sum({a}.{c})::decimal(38,2) {a}{c}, count({a}.{c}) n{a}{c}' for a in left for c in 'xy')
    tests = [t for t in tests if t]
    where = '\nwhere ' + ' and '.join(tests) if tests else ''
    return f'select {C(["", "", "t0.k g, "])}count(*) n, {sums} from {text}{where}'


def grouped(q): return q + ('\ngroup by all order by g' if ' g, count' in q[:30] else '')


def told(options, queries):
    """The rows of each query as text, or what went wrong."""
    try: r = subprocess.run([BIN, '--no-init', *options, ';\n'.join(f"select 'mark'; {q}" for q in queries)], capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired: return ['hung'] * len(queries)
    if r.returncode and len(queries) > 1: return [told(options, [q])[0] for q in queries]
    if r.returncode: return [r.stderr[:300]]
    return ['\n'.join(l for l in part.strip().split('\n')[1:] if not l.startswith('time_us')) for part in r.stdout.split('mark\n')[1:]]


def alike(rows, text):
    got = [l.split(',') for l in text.split('\n') if ',' in l and l[:1] in '-0123456789N']
    want = [['NULL' if v is None else str(v) for v in r] for r in rows]
    def same(a, b):
        if a == b: return True
        if a in ('', 'NULL') or b in ('', 'NULL'): return {a, b} <= {'', 'NULL'}
        return abs(float(a) - float(b)) < 1e-9 * max(1, abs(float(a)))
    return len(got) == len(want) and all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want))


bad = short = 0
queries, skipped = [], 0
for _ in range(N):
    q = grouped(query())
    # DuckDB compares all pairs for some conditions.
    clock = threading.Timer(10, D.interrupt); clock.start()
    try: queries.append((q, D.execute(q).fetchall()))
    except duckdb.Error as e: skipped += 1; print('DuckDB refuses:', str(e)[:200].replace('\n', ' '), '\n', q)
    finally: clock.cancel()
lots = [(options, queries[i:i + 100]) for options in SESSIONS for i in range(0, len(queries), 100)]
with ThreadPoolExecutor(2) as pool: answers = list(pool.map(lambda lot: told(lot[0], [q for q, _ in lot[1]]), lots))
for (options, lot), got_all in zip(lots, answers):
    for (q, want), got in zip(lot, got_all):
        if '--memory' in options and 'out of memory' in got: short += 1
        elif not alike(want, got):
            bad += 1
            print(f'WRONG {options}\n{q}\n  DuckDB: {want[:3]}\n  got: {got[:600]}\n')
print(f'{len(queries)} queries, {len(SESSIONS)} sessions, {bad} wrong, {skipped} refused by DuckDB or too slow there, {short} out of memory with --memory')
if not bad: shutil.rmtree(T)
sys.exit(bad > 0)
