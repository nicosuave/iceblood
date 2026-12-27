# scanned_once.py BIN SEED N: random queries that read one table of 1.2M rows two to four times (joins, windows, EXISTS, groupings,
# UNION ALL, scalar subqueries) with equal filters or filters that imply each other, checked against DuckDB with and without
# `--without share`. For pkg/engine/scanned_once.blood. Ends by saying how many queries shared a scan. Needs duckdb.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-once-')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
order = R.choice(['kind, id', 'id', 'day, kind'])
C.execute(f"""create table e as select i id, case when random() < .03 then null else (random() * 4000)::bigint end usr, 'k' || (random() * 40)::int kind, (random() * 200)::int shop,
    date '2026-01-01' + (i // 12000)::int as day, timestamp '2026-01-01' + to_seconds(i * 7) ts, case when random() < .1 then null else 'item ' || (random() * 900)::int end item, (random() * 9999)::decimal(9, 2) amount
    from range(1200000) r(i) order by {order}""")
C.execute(f"copy e to '{T}/e.parquet' (row_group_size 60000)")

BASE = ["kind = 'k7'", "kind in ('k3', 'k9')", 'shop < 9', "day >= date '2026-03-25'", "kind = 'k5' and shop < 90", "kind = 'k11' and item is not null", 'shop = 17']
MORE = ["day >= date '2026-03-01'", "day < date '2026-02-10'", 'shop < 5', 'shop <= 60', "ts > timestamp '2026-03-01 12:00:00'", "item like '%7%'", 'amount > 5000', 'usr is not null', 'usr % 3 = 1']


def side(base):
    """A subquery over `e` with columns `usr` and `v`."""
    f = base + ''.join(' and ' + R.choice(MORE) for _ in range(R.choice([0, 0, 1, 1, 2])))
    if R.random() < .25:
        x = R.choice(['amount', 'usr', 'shop', 'id'])
        f += f" and {x} {R.choice(['>', '<', '<>'])} (select {R.choice(['avg', 'median', 'count', 'max'])}({x}) from e where {base}{R.choice(['', ' and ' + R.choice(MORE)])})"
    return R.choice([
        f'select usr, id v from e where {f}',
        f'select usr, item v from e where {f}',
        f"select usr, amount v from e where {f}",
        f'select usr, item v from e where {f} qualify row_number() over (partition by usr order by ts, id) = 1',
        f'select usr, count(*) v from e where {f} group by usr',
        f'select usr, max(amount) v from e where {f} group by usr having count(*) > 2',
        f'select usr, id v from e where {f} order by id limit 50',
    ])


def query():
    base = R.choice(BASE)
    said, q = ['count(*)', 'count(z0.v)', 'min(z0.v)'], f'from ({side(base)}) z0'
    wheres = []
    for i in range(1, R.choice([2, 3, 3, 4])):
        kind = R.choice(['left join', 'left join', 'join', 'exists', 'not exists', 'in', 'value', 'full join'])
        s = f'({side(base)}) z{i}'
        # Joins of all rows of a user with each other give too many, so one side is grouped.
        if 'join' in kind:
            q += f' {kind} (select usr, max(v) v from {s} group by usr) z{i} on z{i}.usr = z0.usr'
            said += [f'count(z{i}.v)', f'max(z{i}.v)']
        elif kind == 'in': wheres.append(f'z0.usr in (select usr from {s})')
        elif kind == 'value': said.append(f'(select min(v) from {s})')
        else: wheres.append(f'{kind} (select 1 from {s} where z{i}.usr = z0.usr)')
    q = f"select {', '.join(said)} {q}" + (f" where {' and '.join(wheres)}" if wheres else '')
    if R.random() < .15: q = f"select * from ({q}) union all select {', '.join(['count(*)'] + ['null'] * (len(said) - 1))} from ({side(base)}) z"
    return q


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


files = lambda q: re.sub(r'\bfrom e\b', f"from '{T}/e.parquet' e", q)
os.mkdir(T + '/none')
bad = refused = shared = 0
for i in range(N):
    q = query()
    try: want = sorted([plain(v) for v in x] for x in C.execute(q).fetchall())
    except duckdb.Error: refused += 1; continue
    for more in ['--stats'], ['--without', 'share']:
        r = subprocess.run([BIN, '--folder', T + '/none', *more, files(q)], capture_output=True, text=True, timeout=120)
        shared += re.search(r'shared \d+ for \d+ scans', r.stdout + r.stderr) is not None
        got = 'failed: ' + r.stderr[:300] if r.returncode else sorted([plain(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout.split('time_us')[0])))[1:] if x)
        if got != want: bad += 1; print('BAD', more, files(q), '\n  got ', str(got)[:300], '\n  want', str(want)[:300], flush=True)
print(f'{N} queries ordered by {order}, {refused} refused by DuckDB, {shared} shared a scan, {bad} bad')
sys.exit(bad > 0)
