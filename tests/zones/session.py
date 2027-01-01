"""SET TimeZone against DuckDB: random expressions over moments in sessions of random time zones.

usage: session.py ICEBLOOD [SEED N] [-v]
Each of N rounds takes a zone and compares what 40 expressions make of a column with a zone, one without, a date and a text,
row by row near changes of clocks, as text, so that how moments are shown counts too."""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

args = [a for a in sys.argv[1:] if a != '-v']
BIN = args[0]
seed, N = (int(args[1]), int(args[2])) if len(args) > 2 else (1, 25)
R = random.Random(seed)
ZONES = ['Europe/Berlin', 'America/New_York', 'Asia/Kolkata', 'Australia/Lord_Howe', 'America/St_Johns', 'Pacific/Auckland', 'America/Sao_Paulo', 'Asia/Tokyo', 'Africa/Cairo', 'GMT+3', 'UTC', 'Europe/London']
D = tempfile.mkdtemp().replace('\\', '/')
C = duckdb.connect()

# Not Pacific/Apia: it skipped a whole day in 2011, which ICU doesn't count as one and we do.
def moments(zone):
    """Seconds near changes of clocks, and some that are nowhere near."""
    C.execute(f"set timezone = 'UTC'")
    turns = [r[0] for r in C.execute("""select s from (select s, epoch(timezone(?, to_timestamp(s)))::bigint - s as o from range(946684800, 1893456000, 3600) r(s))
        qualify o != lag(o) over (order by s)""", [zone]).fetchall()]
    out = [R.randrange(-2 * 10**9, 4 * 10**9) for _ in range(6)]
    for _ in range(14):
        if turns: out.append(R.choice(turns) + R.choice([-90000, -5400, -3600, -1800, -1, 0, 1, 1800, 3600, 7200, 86400]))
    # DuckDB begins a few months and quarters an hour late, as October 1952 in Sao Paulo at 01:00. The time zone database says 00:00, and so do we.
    C.execute(f"set timezone = '{zone}'")
    late = {r[0] for r in C.execute("select e from (select unnest(?::bigint[]) e) where hour(date_trunc('quarter', to_timestamp(e))) + hour(date_trunc('month', to_timestamp(e))) > 0", [out]).fetchall()}
    return [e for e in out if e not in late]

LITERALS = []  # What the session's clocks show at some of the round's moments.

def literal(): return "'" + R.choice(LITERALS) + "'"

def interval():
    return R.choice(['interval 1 day', 'interval 1 month', 'interval 3 hours', 'interval 90 minutes', "interval '1 day 2 hours'", 'interval (i) day', 'interval (i) hour', 'interval (i) month'])

def moment(depth=1):
    """An expression with a zone."""
    if depth == 0 or R.random() < .45: return R.choice(['z', 'z', 'z', 'n::timestamptz', 'd::timestamptz', 's::timestamptz', "timestamptz '2024-03-31 02:30'", "timestamptz '2024-07-01 12:00+02'", "'2024-11-03 01:30 America/New_York'::timestamptz"])
    x = moment(depth - 1)
    return R.choice([lambda: f"({x} {R.choice('+-')} {interval()})", lambda: f"date_trunc('{R.choice(['hour', 'day', 'week', 'month', 'quarter', 'year', 'minute'])}', {x})",
                     lambda: f"coalesce({x}, {R.choice(['z', 'n', 'd'])})", lambda: f"case when i > 2 then {x} else n end", lambda: f"greatest({x}, {moment(depth - 1)})",
                     lambda: f"make_timestamptz(year({x}), month({x}), day({x}), 2, 30, 0)", lambda: f"time_bucket(interval {R.choice(['1 day', '1 month', '1 hour'])}, {x})"])()

def expression():
    x, y = moment(), moment()
    part = R.choice(['year', 'month', 'day', 'hour', 'minute', 'dow', 'doy', 'week', 'quarter', 'epoch', 'timezone', 'timezone_hour', 'timezone_minute', 'second', 'isodow'])
    return R.choice([lambda: x, lambda: x, lambda: f"{x}::varchar", lambda: f"{x}::date", lambda: f"{x}::timestamp", lambda: f"{x}::time", lambda: f"extract({part} from {x})",
                     lambda: f"date_part('{part}', {x})", lambda: f"{x} {R.choice(['<', '=', '>='])} {R.choice(['n', 'd', y, chr(39) + '2024-07-01 12:00' + chr(39)])}",
                     lambda: f"date_diff('{R.choice(['hour', 'day', 'month', 'week', 'year'])}', {x}, {y})", lambda: f"strftime({x}, '%Y-%m-%d %H:%M:%S')", lambda: f"last_day({x})", lambda: f"dayname({x})",
                     lambda: f"{x} at time zone '{R.choice(ZONES)}'", lambda: f"n at time zone '{R.choice(ZONES)}'", lambda: f"epoch_ms({x})", lambda: f"'at ' || {x}", lambda: f"{x} in (n, d, z)",
                     lambda: f"{x} between n and z", lambda: f"z in ({literal()}, {literal()})", lambda: f"z not in ({literal()})", lambda: f"{x} between {literal()} and {literal()}",
                     lambda: f"timestamptz {literal()[:-1]}{R.choice(['', '+01', '-04'])}' {R.choice(['<', '=', '>='])} {literal()}", lambda: f"(select max(v) from (values (timestamptz '2001-01-01 12:00+00'), ({literal()})) x(v))", lambda: f"timestamptz {literal()} in ({literal()}, {literal()})", lambda: f"age({x}, n)", lambda: f"{x} - n", lambda: f"hour({x})", lambda: f"date_sub('{R.choice(['hour', 'day', 'month'])}', {x}, {y})"])()

checked = bad = refused = 0
for k in range(N):
    zone = R.choice(ZONES)
    rows = moments(zone)
    f = f'{D}/{k}.parquet'
    C.execute(f"""copy (select i, s, to_timestamp(e) as z, timezone('UTC', to_timestamp(e)) as n, timezone('UTC', to_timestamp(e))::date as d from
        (select unnest(range({len(rows)})) as i, unnest({rows}) as e, unnest([strftime(timezone('UTC', to_timestamp(x)), '%Y-%m-%d %H:%M:%S') for x in {rows}]) as s)) to '{f}'""")
    C.execute(f"set timezone = '{zone}'")
    LITERALS[:] = [r[0] for r in C.execute(f"select strftime(z, '%Y-%m-%d %H:%M:%S') from '{f}' order by i limit 4").fetchall()]
    es = [expression() for _ in range(40)]
    mark = "select 'mark' as m;"
    script = [f"set timezone = '{zone}';"]
    want = []
    for e in es:
        q = f"select {e} as x from '{f}' order by i"
        try: want.append((e, [r[0] for r in C.execute(f"select x::varchar from (select i, {e} as x from '{f}') order by i").fetchall()]))
        except duckdb.Error as x: want.append((e, None))
    # One statement for each, and a run for all: a refusal ends a run, so those go alone.
    def ours(some):
        p = subprocess.run([BIN, script[0] + ' '.join(f"{mark} select x from (select i, {e} as x from '{f}') order by i;" for e in some)], capture_output=True, text=True)
        parts = p.stdout.split('m\nmark\n')[1:]
        return p.returncode, p.stderr.strip(), [[r[0] if r else '' for r in csv.reader(io.StringIO('\n'.join(l for l in part.split('\n')[1:] if not l.startswith('time_us=')))) if r] for part in parts]
    todo = [w for w in want if w[1] is not None]
    while todo:
        code, err, parts = ours([e for e, _ in todo])
        done = len(todo) if code == 0 else len(parts) - (1 if parts and len(parts[-1]) == 0 else 0)
        for (e, w), g in zip(todo[:done], parts):
            checked += 1
            w = ['NULL' if v is None else v for v in w]
            if w != g:
                bad += 1
                i = next((i for i in range(len(w)) if i >= len(g) or w[i] != g[i]), 0)
                print('DIFFERS', zone, '|', e, '| row', i, C.execute(f"select z::varchar, n::varchar, i from '{f}' where i = {i}").fetchall(), '| duckdb', w[i], '| ours', g[i] if i < len(g) else None)
        if code != 0:
            refused += 1
            if '-v' in sys.argv: print('REFUSED', zone, '|', todo[done][0] if done < len(todo) else '', '|', err[-200:])
            done += 1
        todo = todo[done:]
print(f'zones in sessions: {checked} compared, {bad} differ, {refused} refused')
sys.exit(1 if bad or checked < N * 20 else 0)
