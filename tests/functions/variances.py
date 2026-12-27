"""variances.py BIN SEED N: variances, covariances, correlations and regressions of 200,000 to 600,000 rows against DuckDB, with
few and many groups, and their skewness and kurtosis, nulls, filters, values far from 0 for their spread, constants, and groups that begin late or far off.
DuckDB sums plain powers, which cancel far from 0, so for skewness and kurtosis it gets the distances from the mean."""
import csv, io, math, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-variances-'); db = duckdb.connect()
db.execute('set threads = 1'); db.execute(f'select setseed({R.random()})')
tables = []
for k in range(4):
    n = R.randrange(200_000, 600_000)
    x = lambda: C(['random()', '(random() * 1000)::int', 'random() * 1e-3 + 5000', '(random() * 1e6)::decimal(12, 2)', f'case when i < {n // 2} then random() else 900 + random() end', '7.25::double', 'i', '-random() * 1e9'])
    null = lambda e: C([e, e, f'case when random() < {C([.1, .9])} then {e} end'])
    path = f'{T}/t{k}.parquet'
    a = x()
    db.execute(f"copy (select i, case when i < {n // 3} then i % 3 else i % 5 end g, i % 1000 m, {null(a)} a, {null(x())} b, {null(f'{a} * 2 + random()')} c from range({n}) t(i)) to '{path}'")
    tables.append(f"'{path}'")
ONE = ['stddev_samp', 'stddev_pop', 'var_samp', 'var_pop']
TWO = ['covar_pop', 'covar_samp', 'corr', 'regr_slope', 'regr_intercept', 'regr_r2', 'regr_sxx', 'regr_sxy']
SHAPE = ['skewness', 'kurtosis', 'kurtosis_pop']
def call():
    keep = C(['', '', '', f' filter (where i % {C([2, 100])} = 0)'])
    if R.random() < .3: return f"{C(SHAPE)}({C('abc')})" + keep
    return (f"{C(ONE)}({C('abc')})" if R.random() < .5 else f"{C(TWO)}({', '.join(R.sample('abc', 2))})") + keep
def rounding(c):
    """What rounding may add to the result of call `c`: a covariance is as uncertain as the product of both spreads is large, and what is computed from it too."""
    m = re.fullmatch(r'(covar_pop|covar_samp|regr_slope|regr_intercept|regr_sxy)\((\w), (\w)\)(.*)', c)
    if not m: return '1' if c.startswith(('corr', 'regr_r2')) else '0'
    both = lambda f: f'{f}({m[2]}, {m[3]}){m[4]}'
    x, y, n = both('regr_sxx'), both('regr_syy'), both('regr_count')
    return {'covar_pop': f'sqrt({x} * {y}) / nullif({n}, 0)', 'covar_samp': f'sqrt({x} * {y}) / nullif({n}, 0)', 'regr_sxy': f'sqrt({x} * {y})',
        'regr_slope': f'sqrt({y} / nullif({x}, 0))', 'regr_intercept': f'abs({both("regr_avgx")}) * sqrt({y} / nullif({x}, 0))'}[m[1]]
def near(x, y, scale):
    if x is None or y is None: return x is None and y is None
    if math.isnan(x) or math.isnan(y): return math.isnan(x) and math.isnan(y)
    return abs(x - y) <= 3e-6 * max(abs(x), abs(y)) + 1e-8 + 1e-6 * scale
bad = 0
for _ in range(N):
    calls = [call() for _ in range(R.randrange(1, 5))]
    key = C(['1', 'g', 'g', 'm', 'i % 200'])
    # What is 0 but for rounding is as large as rounding makes it.
    table = C(tables)
    q = f"select {key} k, {', '.join(calls)} from {table}{C(['', '', ' where i % 3 > 0'])} group by 1 order by 1"; loose = db.execute(f"select {key} k, {', '.join(rounding(c) for c in calls)} from {q.split(' from ', 1)[1]}").fetchall()
    centred = re.sub(r'(skewness|kurtosis|kurtosis_pop)\((\w)\)', lambda m: f'{m[1]}({m[2]}::double - (select avg({m[2]}) from {table}))', q)
    want = db.execute(centred).fetchall()
    r = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    got = [[None if v in ('NULL', '') else float(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]]
    fits = lambda p, w, l: all(near(x, None if y is None else float(y), float(z or 0)) for x, y, z in zip(p, w, l))
    if r.returncode or len(got) != len(want) or not all(map(fits, got, want, loose)):
        bad += 1; print('BAD', q, r.stderr[-300:], [(p, w) for p, w, l in zip(got, want, loose) if not fits(p, w, l)][:2], flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
