"""infinite_dates.py BINARY SEED N: infinite dates and timestamps, compared with DuckDB row by row. N random expressions over columns of all date and
timestamp types, as DuckDB writes them to Parquet, and over constants. Each is selected, grouped by, sorted by, filtered by and used as a window's frame.
A row group has 100 rows, so that filters also meet bounds that are infinite.
DuckDB refuses some comparisons between types and deviations (`mad`) that iceblood has; those aren't compared."""
import csv, io, random, re, subprocess, sys, tempfile, duckdb
B, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); D = tempfile.mkdtemp().replace('\\', '/'); C = R.choice
db = duckdb.connect(); db.sql("set timezone = 'UTC'"); csv.field_size_limit(10**9)
KINDS = {'d': 'date', 't': 'timestamp', 'z': 'timestamptz', 'n': 'timestamp_ns', 's': 'timestamp_s', 'm': 'timestamp_ms'}
TIMES = ["'infinity'", "'-infinity'", "'inf'", "' -Infinity '", 'null', "'1970-01-01'", "'1969-12-31'", "'2024-02-29'", "'2024-12-31'", "'2000-01-01'", "'1850-07-04'", "'2200-10-05'", "'2024-03-10'"]
def const(k): return f"{C(TIMES)}::{KINDS[k]}"
def table(path, far):
    rows = []
    for i in range(600):
        near = i // 100 % 2 if far else 1
        rows.append(f"({i}, {', '.join((C(TIMES[:5]) if R.random() < (.05 if near else .7) else C(TIMES[4:])) + '::' + t for t in KINDS.values())}, {C(['1', '-3', '20', 'null'])}::int, {C(TIMES)}::varchar)")
    db.sql(f"copy (select * from (values {', '.join(rows)}) x(i, {', '.join(KINDS)}, k, w) order by {C(['i', 'i', 't', 'd'])}) to '{path}' (row_group_size 100)")
UNITS = ['year', 'month', 'day', 'hour', 'week', 'quarter', 'decade', 'minute', 'second', 'millisecond', 'microsecond', 'isoyear', 'century']
# DuckDB compares the minute, second and so on of a date before 1970 as if it were later: only longer units of dates.
LONG = ['year', 'month', 'day', 'week', 'quarter', 'decade', 'isoyear', 'century']
PARTS = UNITS + ['epoch', 'dow', 'isodow', 'doy', 'yearweek', 'era', 'julian']
STEPS = ["interval '1 day'", "interval '-3 months'", "interval '2 hours'", "interval '1 year 5 days'", "interval '0 days'"]
def x(kinds='dtznsm'):
    k = C(kinds)
    return (k if R.random() < .85 else const(k)), k
def moment(depth=2):
    a, k = x()
    for _ in range(R.randint(0, depth)):
        f = R.randint(0, 9)
        if f == 0: a, k = f'({a})::{KINDS[(j := C("dtz" if k != "n" else "dtzn"))]}', j
        elif f == 1: a, k = f"date_trunc('{C(UNITS if k != 'd' else LONG)}', {a})", ('z' if k == 'z' else 't')
        elif f == 2: a, k = f'({a} {C("+-")} {C(STEPS)})', {'d': 't', 's': 't', 'm': 't'}.get(k, k)
        elif f == 3 and k == 'd': a = f'({a} {C("+-")} {C(["k", "5"])})'
        elif f == 4: a = f'{C(["greatest", "least", "coalesce"])}({a}, {const(k)})'
        elif f == 5 and k in 'tz': a, k = f"({a} at time zone '{C(['UTC', 'America/New_York', 'Asia/Tokyo'])}')", {'t': 'z', 'z': 't'}[k]
        elif f == 6 and k in 'dt': a, k = f"time_bucket(interval '{C(['3 days', '2 months', '1 hour'])}', ({a})::timestamp)", 't'
        elif f == 7 and k == 'd': a, k = f"({a} + time '10:30')", 't'
        elif f == 8 and k in 'dtz': a = f'case when k > 0 then {a} else {const(k)} end'
    return a, k
def other():
    a, k = moment(); b = moment(1)[0] if R.random() < .7 else const(C('dtz'))
    return C([lambda: f"date_part('{C(PARTS)}', {a})", lambda: f'{C(["year", "month", "day", "dayofweek", "quarter", "week", "hour", "epoch_ms", "epoch_us", "epoch_ns", "epoch"])}({a})',
        lambda: f'{C(["dayname", "monthname", "last_day"])}({a})', lambda: f"date_diff('{C(UNITS)}', ({a})::timestamp, ({b})::timestamp)", lambda: f"date_sub('{C(UNITS)}', ({a})::timestamp, ({b})::timestamp)",
        lambda: f'age(({a})::timestamp, ({b})::timestamp)', lambda: f"strftime(({a})::timestamp, '{C(['%Y-%m-%d', '%H:%M', '%a %j', 'x'])}')", lambda: f'({a})::varchar', lambda: f'to_json({a})::varchar', lambda: f'[{a}, {const(k)}]::varchar',
        lambda: f'{C(["isfinite", "isinf"])}({a})', lambda: f'({a}) {C(["=", "<", "<=", ">", ">=", "<>", "is distinct from"])} ({b})', lambda: f"try_cast(w as {C(list(KINDS.values()))})", lambda: f"try_strptime(w, '{C(['%Y-%m-%d', '%d.%m.%Y'])}')",
        lambda: f"{{'a': {a}}}::varchar", lambda: f'try_cast(({a})::timestamp as time)', lambda: f'({a}) between ({b}) and ({const(k)})', lambda: f'year({a}) {C("=<>")} {C([2024, 1970, 2000])}', lambda: f"d - {const('d')}"])()
def query(t):
    f, r = f"'{t}'", R.random(); a = moment()[0]; e = other() if R.random() < .7 else a
    if r < .35: return f'select i, {e} as v from {f} order by i'
    if r < .45: return f"select i, {e} as v from (select unnest(range(2)) as i, {', '.join(const(k) + ' as ' + k for k in KINDS)}, 1 as k, {C(TIMES)}::varchar as w) order by i"
    if r < .65: return f'select i from {f} where {C(["", "not "])}({C([f"{a} {C(['=', '<', '<=', '>', '>=', '<>'])} {const(C('dtz'))}", f"year({a}) {C(['=', '<', '>='])} {C([2024, 1970, 2000])}", f"({e}) is null", f"date_trunc('{C(LONG)}', {a}) {C(['=', '<', '>='])} {const('t')}"])}) order by i'
    if r < .75: return f'select {e} as v, count(*), min({a}), max({a}), count(distinct {a}) from {f} group by 1 order by 1 nulls first'
    if r < .85: return f"select k, {C(['avg', 'median', 'min', 'max', 'mad', 'count'])}({C('dtz' if r < .8 else 'dt')} {C(['', '', 'order by i'])}), {C(['quantile_disc', 'quantile_cont'])}(t, {C([.1, .5, .75])}), arg_max(i, (t, i)), avg(n) from {f} {C(['', 'where i < 60', 'where isfinite(t)'])} group by k order by k nulls first"
    if r < .93: o = C('dt'); return f"select i, sum(i) over (order by {o} {C(['', 'desc'])} range between {C(['unbounded preceding', C(STEPS[::2]) + ' preceding'])} and {C(['current row', C(STEPS[::2]) + ' following'])}), avg({o}) over (partition by k) from {f} order by i"
    return f'select i, row_number() over (order by {a} {C(["", "desc"])} nulls last, i) from {f} order by i'
def value(v): return 'NULL' if v is None else v
def close(a, b):
    try: return a == b or abs(float(a) - float(b)) <= 1e-9 * max(1, abs(float(a)))
    # On the way to infinity doubles have no single microseconds.
    except ValueError: return re.sub(r'(\d{5}-.*\.\d\d)\d{4}', r'\1', a) == re.sub(r'(\d{5}-.*\.\d\d)\d{4}', r'\1', b)
bad = refused = apart = 0
for n in range(N):
    if n % 25 == 0: t = f'{D}/{n}.parquet'; table(t, n % 50 == 0)
    q = query(t)
    try: want = [[value(v) for v in r] for r in db.sql(f'select columns(*)::varchar from ({q})').fetchall()]
    except duckdb.Error as e: want = str(e).split('\n')[0]
    p = subprocess.run([B, '--no-init', q], capture_output=True, text=True, timeout=60)
    got = p.stderr.strip()[:300] if p.returncode else list(csv.reader(io.StringIO(p.stdout)))[1:]
    if isinstance(want, str) or isinstance(got, str):
        if p.returncode not in (0, 1): bad += 1; print('CRASH', q, '\n  ', got)
        elif isinstance(want, str) and (isinstance(got, str) or 'explicit cast' in want or 'in timestamp subtraction' in want): refused += 1
        else: apart += 1; print('ONE REFUSES', q, '\n   DuckDB', str(want)[:150], '\n   ours  ', str(got)[:150])
        continue
    if len(want) != len(got) or any(len(a) != len(b) or not all(map(close, a, b)) for a, b in zip(want, got)):
        bad += 1; k = next((i for i in range(min(len(want), len(got))) if not all(map(close, want[i], got[i]))), 0)
        print('BAD', q, '\n   rows', len(want), len(got), 'DuckDB', want[k:k + 1], 'ours', got[k:k + 1])
print(f'{SEED}: {N} queries, {bad} bad, {apart} refused by one, {refused} refused by DuckDB'); sys.exit(bad > 0)
