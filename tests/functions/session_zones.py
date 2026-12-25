"""session_zones.py BINARY SEED N [--refused]: queries under a session time zone, compared with DuckDB row by row. Columns of TIMESTAMPTZ, TIMESTAMP, DATE,
TIMETZ and text from Parquet, many of the moments near changes of the clocks, are cast, printed, truncated, taken apart, shifted, grouped, filtered and joined.
Constants beside the columns, since both have code of their own. --refused also prints what only one of both refuses."""
import csv, io, random, subprocess, sys, tempfile, duckdb
B, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); C = R.choice; D = tempfile.mkdtemp().replace('\\', '/')
db = duckdb.connect(); csv.field_size_limit(10**9)
ZONES = ['America/New_York', 'Europe/Berlin', 'Asia/Kolkata', 'Australia/Lord_Howe', 'America/St_Johns', 'Pacific/Auckland', 'America/Los_Angeles', 'Asia/Tokyo', 'UTC', 'Etc/GMT+8', 'Africa/Casablanca', 'America/Sao_Paulo', 'Asia/Kathmandu']
# Changes of the clocks and far years. Left out: a day that a zone skipped (Samoa, 2011), which DuckDB goes round when it goes back, and years before
# Christ, which DuckDB counts by era in a TIMESTAMPTZ.
NEAR = ['2024-03-10 07:00:00', '2024-11-03 06:00:00', '2024-03-31 01:00:00', '2024-10-27 01:00:00', '2024-09-28 14:00:00', '2024-04-06 15:00:00', '2018-02-18 02:00:00', '1970-01-01 00:00:00', '2024-02-29 12:00:00', '2024-12-31 23:30:00', '1999-12-31 23:59:59.999999', '1950-06-01 00:00:00', '2090-07-01 00:00:00']
def stamp():
    s = C(NEAR)
    return s if R.random() < .2 else str(db.sql(f"select '{s}'::timestamp + interval '{R.randint(-10800, 10800)} seconds'").fetchall()[0][0])
OFFSETS = ['', '', '+00', '-05', '+05:30', ' UTC', 'Z', ' America/New_York']
def const(k):
    s = stamp(); far = R.random() < .03
    if far: s = C(['infinity', '-infinity'])
    return {'z': f"'{s}{'' if far else C(OFFSETS)}'::timestamptz", 't': f"'{s}'::timestamp", 'd': f"'{s}'::date", 'o': f"'{R.randint(0, 23):02}:{R.randint(0, 59):02}:00{C(['', '+00', '-05', '+05:30'])}'::timetz"}[k]
def table(path):
    row = lambda i: f"({i}, " + ', '.join('null' if R.random() < .05 else const(k) + ('::varchar' if k == 'o' else '') for k in 'ztdo') + f", '{stamp()}{C(OFFSETS)}', {R.randint(0, 5)})"
    db.sql(f"copy (select * from (values {', '.join(map(row, range(400)))}) x(i, z, t, d, o, w, g) order by {C(['i', 'z', 't'])}) to '{path}' (row_group_size 100)")
UNITS = ['year', 'month', 'day', 'hour', 'week', 'quarter', 'minute', 'second', 'decade', 'isoyear']
PARTS = UNITS + ['epoch', 'dow', 'isodow', 'doy', 'yearweek', 'era', 'timezone', 'timezone_hour', 'timezone_minute', 'century']
STEPS = ["interval '1 day'", "interval '1 month'", "interval '-3 months'", "interval '24 hours'", "interval '30 minutes'", "interval '1 year 2 days'", "interval '-1 week'",
         "interval '1 month 3 hours'", "interval '-1 month 5 hours'", "interval '1 month -2 days 7 hours'", 'to_months(i % 3 - 1) + to_hours(i % 11 - 5)', "interval '2 months' - to_hours(i % 13)"]
TYPE = {'z': 'timestamptz', 't': 'timestamp', 'd': 'date', 'o': 'timetz'}
def x(k): return k if R.random() < .8 else const(k)
def moment(k, depth=2):
    "An expression of the type k."
    if depth == 0 or R.random() < .3: return x(k)
    m = lambda j: moment(j, depth - 1)
    if k == 'z': return C([lambda: f"({m('z')} {C('+-')} {C(STEPS)})", lambda: f"date_trunc('{C(UNITS)}', {m('z')})", lambda: f"({m('t')})::timestamptz", lambda: f"({m('d')})::timestamptz", lambda: f"({m('t')} at time zone '{C(ZONES)}')",
        lambda: 'w::timestamptz', lambda: 'try_cast(w as timestamptz)', lambda: f"(({m('z')})::varchar)::timestamptz", lambda: f"time_bucket({C(STEPS[:2] + STEPS[3:5])}, {m('z')})", lambda: f"{C(['greatest', 'coalesce', 'least'])}({m('z')}, {m('z')})",
        lambda: f"case when g > 2 then {m('z')} else {m('z')} end", lambda: f"make_timestamptz(2024, {R.randint(1, 12)}, {R.randint(1, 28)}, {R.randint(0, 23)}, 30, 1.5)", lambda: f"to_timestamp(epoch({m('z')}))"])()
    if k == 't': return C([lambda: f"({m('z')})::timestamp", lambda: f"({m('z')} at time zone '{C(ZONES)}')", lambda: f"({m('t')} {C('+-')} {C(STEPS)})", lambda: f"date_trunc('{C(UNITS)}', {m('t')})", lambda: f"({m('d')} + time '10:30')"])()
    if k == 'd': return C([lambda: f"({m('z')})::date", lambda: f"({m('t')})::date", lambda: f"last_day({m('t')})", lambda: f"({m('d')} + g)", lambda: f"date_trunc('{C(UNITS[:3])}', {m('z')})::date"])()
    return C([lambda: f"({m('z')})::timetz", lambda: f"({x('z')})::timetz", lambda: f"({x('t')})::time::timetz", lambda: f"({m('o')} + interval '3 hours')"])()
def other():
    k = C('zzzztdo'); a, b = moment(k), moment(k, 1); p = C(PARTS) if k != 'o' else C(['hour', 'minute', 'second', 'milliseconds', 'microseconds', 'timezone', 'timezone_hour', 'timezone_minute', 'epoch'])
    if k == 'o': return C([lambda: f"({a})::varchar", lambda: f"date_part('{p}', {a})", lambda: f"({a}) {C(['=', '<', '>='])} ({b})", lambda: f"({a})::time"])()
    return C([lambda: f"({a})::varchar", lambda: f"date_part('{p}', {a})", lambda: f"{C(['year', 'month', 'day', 'hour', 'dayofweek', 'week', 'epoch_ms', 'epoch'])}({a})", lambda: f"date_diff('{C(UNITS)}', {a}, {b})", lambda: f"date_sub('{C(UNITS + ['era'] * (k == 'z'))}', {a}, {b})", lambda: f"date_sub('{C(UNITS)}', {a}, {b})",
        lambda: f"case when isfinite({a}) and isfinite({b}) then age({a}, {b}) end", lambda: f"({a}) - ({b})", lambda: f"strftime({a}, '{C(['%Y-%m-%d %H:%M %z', '%a %d %b %I %p', '%H %Z', '%j %U'])}')", lambda: f"({a}) {C(['=', '<', '<=', '>', '<>'])} ({moment(C('ztd'), 1)})", lambda: f"to_json({a})::varchar",
        lambda: f"[{a}, {b}]::varchar", lambda: f"{{'a': {a}}}::varchar", lambda: f"({a}) || '|'", lambda: f"date_part(['year', 'day', 'hour'], {a})::varchar", lambda: f"{C(['dayname', 'monthname'])}({a})", lambda: f"concat({a}, g)", lambda: f"({a})::time",
        lambda: f"strptime(strftime({a}, '%Y-%m-%d %H:%M:%S %z'), '%Y-%m-%d %H:%M:%S %z')", lambda: f"format('{{}}', ({a})::varchar)"])()
def query(t):
    # A TIMETZ of a Parquet file is a TIME in iceblood.
    f, r = f"(select * replace (o::timetz as o) from '{t}')", R.random(); k = C('zzztd'); a = moment(k); e = other() if R.random() < .75 else moment(C('zztdo'))
    if r < .45: return f'select i, {e} as v from {f} order by i'
    if r < .7: return f"select i from {f} where {C([f'{x(k)} {C(['=', '<', '>=', '<>'])} {const(C('ztd'))}', f'{a} {C(['<', '>='])} {const(k)}', f'({x('z')})::date {C(['=', '<', '>='])} {const('d')}', f'({e}) is null', f'''date_trunc('{C(UNITS)}', z) = date_trunc('{C(UNITS)}', {const('z')})''', f'year(z) = 2024', f'z between {const('z')} and {const('z')}', f'z in ({const('z')}, {const('t')})'])} order by i"
    if r < .82: return f'select {e} as v, count(*), min({a}), max(z), count(distinct z::date) from {f} group by 1 order by 1 nulls first'
    if r < .88: return f"select a.i, count(*), min(b.i) from {f} a join {f} b on {C(['a.z::date = b.d', 'a.t::timestamptz = b.z', 'a.z = b.t', 'a.w::timestamptz = b.z', 'a.o = b.o', 'a.z >= b.d and a.z < b.d + 1', f'''date_trunc('{C(UNITS)}', a.z) = date_trunc('day', b.z)'''])} group by a.i order by a.i"
    step = lambda: C(["interval '1 day'", "interval '1 month'", "interval '24 hours'", "interval '30 minutes'", "interval '1 year 2 days'", "interval '1 month 3 hours'", 'interval (g) days', 'interval (g) months', 'to_months(g) + to_hours(3)'])
    edge = C([f'{step()} preceding and current row', f'{step()} preceding and {step()} following', f'current row and {step()} following', f'unbounded preceding and {step()} following'])
    return f"select i, {C(['count(*)', 'sum(i)', 'min(i)', 'count(distinct g)', 'max(d)'])} over ({C(['', 'partition by g '])}order by {C(['z', 'z', 'z desc', 'z nulls first', 't'])} range between {edge}), lag(z::date) over (partition by g order by z, i), max(z::varchar) over (partition by z::date) from {f} order by i"
def close(a, b):
    try: return a == b or abs(float(a) - float(b)) <= 1e-9 * max(1, abs(float(a)))
    except ValueError: return False
bad = refused = apart = 0
for n in range(N):
    if n % 25 == 0: db.sql("set timezone = 'UTC'"); t = f'{D}/{n}.parquet'; table(t)
    zone = C(ZONES); q = query(t); db.sql(f"set timezone = '{zone}'")
    try: want = [['NULL' if v is None else v for v in r] for r in db.sql(f'select columns(*)::varchar from ({q})').fetchall()]
    except duckdb.Error as e: want = str(e).split('\n')[0]
    db.sql("set timezone = 'UTC'")
    p = subprocess.run([B, '--no-init', f"set timezone = '{zone}'; {q}"], capture_output=True, text=True, timeout=60)
    got = p.stderr.strip()[:300] if p.returncode else list(csv.reader(io.StringIO(p.stdout)))[1:]
    if isinstance(want, str) or isinstance(got, str):
        if p.returncode not in (0, 1): bad += 1; print('CRASH', zone, q, '\n  ', got)
        elif isinstance(want, str) and isinstance(got, str): refused += 1
        else:
            apart += 1
            if '--refused' in sys.argv: print('ONE REFUSES', zone, q, '\n   DuckDB', str(want)[:150], '\n   ours  ', str(got)[:150])
        continue
    if len(want) != len(got) or any(len(a) != len(b) or not all(map(close, a, b)) for a, b in zip(want, got)):
        bad += 1; k = next((i for i in range(min(len(want), len(got))) if not all(map(close, want[i], got[i]))), 0)
        print('BAD', zone, q, '\n   rows', len(want), len(got), 'DuckDB', want[k:k + 1], 'ours', got[k:k + 1])
print(f'{SEED}: {N} queries, {bad} bad, {apart} refused by one, {refused} refused by both'); sys.exit(bad > 0)
