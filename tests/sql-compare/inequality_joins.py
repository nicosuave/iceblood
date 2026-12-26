# Differential test of inequality joins against DuckDB: point in range, overlap, containment and one-sided predicates, for
# every join type, with and without an equality key, over nullable integers, doubles, decimals, dates and timestamps.
# BIN SEED N. "ordered" counts the joins that probed a sorted build side.
from place import TESTS
import sys, random, subprocess, duckdb, csv, io
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect()
def table(n):
    """Rows of a point `p`, a range `a` to `b`, a key `g` and a number `i`, as SQL that both engines read alike."""
    span = C([20, 300, 5000]); wide = C([3, 40, 1000]); m1, m2 = R.randrange(1, 9999, 2), R.randrange(1, 9999, 2)
    null = lambda x: C([x, x, f'case when i % {C([2, 7, 50])} = 1 then null else {x} end'])
    p, a = null(f'(i * {m1}) % {span}'), null(f'(i * {m2}) % {span}')
    b = null(f'(i * {m2}) % {span} + (i * 31) % {wide}')
    g = null(f'i % {C([1, 3, 40])}')
    return p, a, b, g, n
def gen():
    kind = C(['num', 'num', 'real', 'dec', 'date', 'ts', 'least'])
    f = {'num': lambda x: x, 'real': lambda x: f"case when {x} % 97 = 5 then 'nan'::double when {x} % 97 = 6 then '-inf'::double when {x} % 97 = 7 then -0.0::double else ({x})::double / 4 - 2 end",
         'dec': lambda x: f'({x})::decimal(12, 2)', 'date': lambda x: f"date '2020-01-01' + ({x})::int", 'ts': lambda x: f"timestamp '2020-01-01' + to_seconds(({x}) * 7)",
         'least': lambda x: f'case when {x} % 5 = 1 then -9223372036854775808 when {x} % 5 = 2 then 9223372036854775807 else {x} end'}[kind]
    def side(n):
        p, a, b, g, n = table(n)
        return f'(select i, {f(p)} p, {f(a)} a, {f(b)} b, {g} g from range({n}) t(i))'
    big, small = C([1, 700, 5000, 9000]), C([0, 1, 5, 16, 40, 300, 2000])
    x, y = side(big), side(small)
    if C([0, 1]): x, y = y, x
    lt, gt = lambda: C(['<', '<=']), lambda: C(['>', '>='])
    conds = C([lambda: [f'x.p {gt()} y.a', f'x.p {lt()} y.b'], lambda: [f'y.p {gt()} x.a', f'y.p {lt()} x.b'], lambda: ['x.p between y.a and y.b'], lambda: [f'x.a {lt()} y.b', f'y.a {lt()} x.b'],
               lambda: [f'x.a {gt()} y.a', f'x.b {lt()} y.b'], lambda: [f'x.p {lt()} y.p'], lambda: [f'x.p {gt()} y.p', f'x.i {lt()} y.i', f'x.a {lt()} y.b'], lambda: [f'x.p {gt()} y.a', f'x.p {gt()} y.b', f'x.p {lt()} y.b']])()
    if kind == 'num' and C([0, 0, 1]): conds = [k.replace('y.b', '(y.b + 1)').replace('x.p', '(x.p - 1)') for k in conds]
    if C([0, 1]): conds.append('x.g = y.g')
    if C([0, 0, 0, 1]): conds.append(C(['x.i % 3 <> y.i % 3', 'x.i % 2 = 0', 'y.i % 5 > 0']))
    R.shuffle(conds); on = ' and '.join(conds)
    sums = 'count(*), sum(x.i), sum(y.i), sum(x.i * (y.i % 13)), min(y.a), max(x.p)'
    how = C(['join', 'join', 'join', 'where', 'left join', 'right join', 'full join', 'exists', 'not exists', 'mark', 'left group'])
    if how == 'where': return f'select {sums} from {x} x, {y} y where {on}'
    if how == 'left group': return f'select x.i, count(y.i), sum(y.i) from {x} x left join {y} y on {on} group by x.i order by 1'
    if how in ('exists', 'not exists'): return f'select count(*), sum(x.i), min(x.a) from {x} x where {how} (select 1 from {y} y where {on})'
    if how == 'mark': return f'select count(*), sum(x.i) from {x} x where x.i % 7 = 0 or exists (select 1 from {y} y where {on})'
    return f'select {sums} from {x} x {how} {y} y on {on}'
def norm(v):
    if v is None or v == 'NULL': return 'NULL'
    try: return '%.9g' % float(v)
    except (ValueError, TypeError): return str(v)
ok = bad = refused = rows = ordered = 0
for i in range(N):
    q = gen(); opts = C([[], [], ['--workers', '1'], ['--memory', '1'], ['--without', 'range-joins']])
    try: want = [[norm(v) for v in x] for x in c.execute(q).fetchall()]
    except duckdb.Error as e:
        refused += 1
        if refused < 3: print(str(e)[:300], q)
        continue
    r = subprocess.run([B, *opts, q], capture_output=True, text=True)
    got = [[norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]]
    if r.returncode or got != want: bad += 1; print('BAD', opts, q, r.stderr[-500:], got[:2], want[:2], flush=True)
    else: ok += 1
    rows += len(want) > 0 and want[0][0] not in ('0', 'NULL')
    ordered += ' ordered by ' in subprocess.run([B, *opts, 'explain analyze ' + q], capture_output=True, text=True).stdout
print(seed, 'ok', ok, 'bad', bad, 'DuckDB refused', refused, 'with matches', rows, 'ordered', ordered)
sys.exit(bool(bad))
