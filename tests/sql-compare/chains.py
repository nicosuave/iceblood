# chains.py BIN SEED N: random chains of two to four steps that give more rows than they got (joins by <, BETWEEN, few keys, ASOF, cross
# joins, unnest) and of EXISTS, against DuckDB. The first makes far over the 65,536 pairs of a batch that a join gathers before it passes
# them on, so what follows runs while it still has some to make. Each query runs with several numbers of workers, little memory and
# shortcuts off. Needs duckdb.
import os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; D = duckdb.connect(config={'temp_directory': tempfile.mkdtemp(prefix='iceblood-chains-'), 'max_temp_directory_size': '4GB'})
SESSIONS = [[], ['--workers', '1'], ['--workers', '4', '--memory', '40'], ['--workers', '3', '--without', 'range-joins,semi,share'], ['--payload', 'early'], ['--payload', 'late', '--workers', '2']]
SPREAD = 6000


def table(n, keys):
    """`n` rows: x and y over about 0 to SPREAD, sometimes null, and k of few values."""
    def value(): return f"{'case when i % 7 = 3 then null else ' if R.random() < .2 else '('}(i * {C([1, 31, 7919])} + {R.randrange(99)}) % {n} * {max(1, SPREAD // n)}{C(['::int', '::int', '::bigint', '::double', '::decimal(12,2)'])}"
    def whole():
        v = value()
        return v + ' end' if v.startswith('case') else v + ')'
    return f'(select {whole()} x, {whole()} y, (i * 13 % {keys})::int k from range({n}) t(i))'


def step(j, factor, left):
    """The FROM item number `j`, which gives about `factor` rows for each it gets, and how many tables it adds."""
    a, me = C(left), f't{j}'
    p, q = f'{a}.{C("xy")}', C('xy')
    how = C(['', '', 'left '])
    kind = C(['less', 'less', 'less', 'between', 'key', 'key less', 'cross', 'unnest', 'asof', 'exists', 'exists'])
    whole = max(1, round(factor))
    if kind == 'less': return f'{how}join {table(2 * whole, 5)} {me} on {me}.{q} {C(["<", "<=", ">", ">="])} {p}', '', True
    if kind == 'between': return f'{how}join {table(min(4000, 20 * whole), 5)} {me} on {me}.{q} between {p} - {SPREAD // 40} and {p} + {SPREAD // 40}', '', True
    if kind == 'key': return f'{how}join {table(whole * 5, 5)} {me} on {me}.k = {a}.k', '', True
    if kind == 'key less': return f'{how}join {table(whole * 10, 5)} {me} on {me}.k = {a}.k and {me}.{q} {C(["<", ">="])} {p}', '', True
    if kind == 'cross': return f'cross join {table(whole, 5)} {me}', '', True
    if kind == 'unnest': return f'cross join lateral (select u x, {a}.k + u y, u % 5 k from unnest(range({whole}{C(["", f" + {a}.k"])})) v(u)) {me}', '', True
    if kind == 'asof': return f'asof {how}join {table(C([50, 3000]), 5)} {me} on {me}.k = {a}.k and {me}.{q} {C(["<", "<="])} {p}', '', True
    b = C(left)
    return '', f"{C(['', 'not '])}exists (select 1 from {table(C([3, 40, 900]), 5)} {me} where {me}.{q} {C(['<', '>='])} {p}{C(['', f' and {me}.y > {b}.y', f' and {me}.k = {b}.k'])})", False


def query():
    n = C([300, 3000, 5000])
    text, left, tests, budget = f'{table(n, 5)} t0', ['t0'], [], 12_000_000 / n
    for j in range(1, C([3, 3, 4, 5])):
        factor = min(budget, C([40, 200, 1500])) if j == 1 else min(budget, C([1, 3, 12]))
        item, test, adds = step(j, factor, left)
        if test: tests.append(test)
        else:
            text += '\n  ' + item
            budget = max(1, budget / max(1, factor))
        if adds: left.append(f't{j}')
    sums = ', '.join(f'sum({a}.{c})::decimal(38,2) {a}{c}, count({a}.{c}) n{a}{c}' for a in left for c in 'xy')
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


bad = 0
queries, skipped = [], 0
for _ in range(N):
    q = grouped(query())
    try: queries.append((q, D.execute(q).fetchall()))
    except duckdb.Error as e: skipped += 1; print('DuckDB refuses:', str(e)[:200].replace('\n', ' '), '\n', q)
for options in SESSIONS:
    for (q, want), got in zip(queries, told(options, [q for q, _ in queries])):
        if not alike(want, got):
            bad += 1
            print(f'WRONG {options}\n{q}\n  DuckDB: {want[:3]}\n  got: {got[:600]}\n')
print(f'{len(queries)} queries, {len(SESSIONS)} sessions, {bad} wrong, {skipped} refused by DuckDB')
sys.exit(bad > 0)
