# range_joins.py BIN SEED N: random joins on inequalities between a clustered table and a small one whose bounds are columns,
# expressions, constants or aggregates, checked against DuckDB with and without `--without keys,apart`. For learn_ranges in
# pkg/engine/region.blood and for pkg/engine/constants.blood. Ends by checking that such queries open only the files they need.
# Needs duckdb, pyarrow and pyiceberg.
import csv, datetime as dt, decimal, io, os, random, re, shutil, subprocess, sys, tempfile
import duckdb, pyarrow as pa
from pyiceberg.catalog.memory import InMemoryCatalog
from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.transforms import MonthTransform
from pyiceberg.types import *

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-ranges-')
cat = InMemoryCatalog('t', warehouse=f'file://{T}/lake')
cat.create_namespace('d')
C = duckdb.connect()
C.execute("set timezone = 'UTC'")
START = dt.date(2026, 1, 1)
S = Schema(NestedField(1, 'x', LongType()), NestedField(2, 'day', DateType()), NestedField(3, 'ts', TimestampType()), NestedField(4, 'p', DecimalType(9, 2)), NestedField(5, 's', StringType()), NestedField(6, 'k', IntegerType()))
W = Schema(NestedField(1, 'n', StringType()), NestedField(2, 'lo', DateType()), NestedField(3, 'hi', DateType()), NestedField(4, 'a', LongType()), NestedField(5, 'b', IntegerType()), NestedField(6, 'q', DecimalType(9, 2)))


def make(name, schema, parts, spec=PartitionSpec()):
    t = cat.create_table(f'd.{name}', schema, location=f'file://{T}/lake/{name}', partition_spec=spec)
    A = schema.as_arrow()
    parts = [pa.table({f.name: pa.array([r[i] for r in p], f.type) for i, f in enumerate(A)}, schema=A) for p in parts]
    for p in parts: t.append(p)
    m = f'{T}/lake/{name}/metadata/'
    shutil.copy(t.metadata_location.replace('file://', ''), m + 'v1.metadata.json')
    open(m + 'version-hint.text', 'w').write('1')
    C.register(name + '_arrow', pa.concat_tables(parts))
    C.execute(f'create table {name} as from {name}_arrow')


def big(gaps):
    out = []
    for f in range(12):
        rows = []
        for _ in range(60):
            d = START + dt.timedelta(days=f * 3 + R.randrange(3))
            r = [f * 100 + R.randrange(100), d, dt.datetime(d.year, d.month, d.day, R.randrange(24), R.randrange(60)), decimal.Decimal(f * 400 + R.randrange(400)) / 100, R.choice(['a', 'b', 'c']), R.randrange(8)]
            rows.append([None if gaps and R.random() < .1 else v for v in r])
        out.append(rows)
    return out


make('solid', S, big(False)); make('gaps', S, big(True))
for name, rows, gaps in ('few', 4, 0), ('holes', 5, .3), ('lone', 1, 0), ('none', 0, 0):
    one = lambda i: [f'w{i}', (lo := START + dt.timedelta(days=R.randrange(-3, 36))), lo + dt.timedelta(days=R.randrange(6)), R.randrange(-50, 1250), R.randrange(0, 5), decimal.Decimal(R.randrange(4800)) / 100]
    make(name, W, [[[None if R.random() < gaps else v for v in one(i)] for i in range(rows)]])


# One partition, file and manifest a month.
make('months', Schema(NestedField(1, 'x', LongType()), NestedField(2, 'tz', TimestamptzType())),
     [[[m * 100 + i, dt.datetime(2026, m, R.randrange(1, 29), R.randrange(24), R.randrange(60), tzinfo=dt.timezone.utc)] for i in range(50)] for m in range(1, 13)],
     PartitionSpec(PartitionField(2, 1000, MonthTransform(), 'tz_month')))


def day(): return f"date '{START + dt.timedelta(days=R.randrange(-3, 40))}'"


def small():
    """A relation called w with the columns n, lo, hi, a, b and q, and the CTEs it reads."""
    k = R.randrange(8)
    if k < 3: return [], R.choice(['few', 'holes', 'lone', 'none'])
    if k == 3:
        c = [f"t as (select {day()} as today, {R.randrange(1200)} as z)"]
        return c + [f"v as (select 'x' n, today - {R.randrange(9)} lo, today hi, z a, 2 b, z / 25.0 q from t" + R.choice(['', f" union all select 'y', today, today + 3, z + 40, 1, 3.5 from t"]) + ')'], 'v'
    if k == 4: return [f"v as (select 'g' || i n, {day()} - i::int lo, {day()} - i::int + 1 hi, i * 90 a, i::int b, i * 2.5 q from generate_series(1, {R.randrange(1, 6)}) g(i))"], 'v'
    if k == 5: return [f"v(n, lo, hi, a, b, q) as (values ('p', {day()}, {day()}, {R.randrange(1200)}, 3, 7.25){R.choice(['', f', (null, {day()}, null, null, 1, 9.5)'])})"], 'v'
    if k == 6: return ["v as (select min(n) n, max(lo) lo, max(hi) hi, min(a) a, max(b) b, max(q) q from few)"], 'v'
    return [f"v as (select {R.choice(['null', repr('c')])}::varchar n, {day()} lo, {R.choice([day(), 'null::date'])} hi, {R.randrange(1200)}::bigint a, 2 b, 11.5 q)"], 'v'


def test(d=0):
    """A condition between s and w."""
    k = R.randrange(15 if d < 1 else 12)
    op = R.choice(['<', '<=', '>', '>=', '>=', '<'])
    n = R.randrange(6)
    if k == 0: return f's.day >= w.lo and s.day < w.hi'
    if k == 1: return f's.day {op} w.lo - {n}'
    if k == 2: return f's.day >= w.lo - {n} and s.day <= w.lo + w.b'
    if k == 3: return f's.ts {op} w.lo + interval {n} day'
    if k == 4: return f's.ts::date between w.lo - w.b and w.hi'
    if k == 5: return f's.x {op} w.a * {R.choice([1, 2, -1])} + {n * 30}'
    if k == 6: return f's.x + {n * 10} {op} w.a'
    if k == 7: return f's.p {op} w.q {R.choice(["", "/ 2", "+ w.b", "* 1.5"])}'
    if k == 8: return f"date_trunc('day', s.ts) = w.lo + {n}"
    if k == 9: return f'(s.day = w.lo or s.day = w.hi)'
    if k == 10: return f's.day in (w.lo, w.hi - 1)'
    if k == 11: return R.choice([f's.x {op} w.a * 9000000000000000', f's.x {op} w.a // (w.b - 2)', 'w.lo < w.hi', f's.k {op} w.b', f'w.a {op} s.x'])
    return f'{test(d + 1)} {R.choice(["and", "and", "and", "or"])} {test(d + 1)}'


def query():
    ctes, w = small()
    s = R.choice(['solid', 'gaps'])
    on = test()
    if R.random() < .3: on += ' and s.k = w.b'
    k = R.randrange(9)
    aggs = "count(*), sum(s.x), min(s.day), max(s.ts), sum(s.p)"
    if k < 3: q = f'select w.n, {aggs} from {s} s, {w} w where {on} group by 1'
    elif k == 3: q = f'select w.n, count(s.x), sum(s.x), min(s.day) from {w} w left join {s} s on {on} group by 1'
    elif k == 4: q = f'select s.s, count(w.n), count(*), sum(s.x) from {s} s left join {w} w on {on} group by 1'
    elif k == 5: q = f'select s.s, {aggs} from {s} s where {R.choice(["", "not "])}exists (select 1 from {w} w where {on}) group by 1'
    elif k == 6: q = f'select count(*), sum(s.x), count(w.n) from {s} s full join {w} w on s.k = w.b and {on}'
    elif k == 7: q = f'select w.n, {aggs}, count(distinct u.s) from {s} s join {w} w on {on} join solid u on u.x = s.x where u.day >= w.lo - 9 group by 1'
    else:
        c = R.choice(['lo', 'hi'])
        q = f'select s.s, {aggs} from {s} s join {s} u on s.x = u.x and s.day >= (select {R.choice(["max", "min"])}({c}) from {w}) - {R.randrange(9)} where s.day < (select max(lo) + 5 from {w}) group by 1'
    return ('with ' + ', '.join(ctes) + ' ' if ctes else '') + q


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


def ice(q, *more):
    r = subprocess.run([BIN, '--folder', T + '/lake', *more, q], capture_output=True, text=True, timeout=60)
    if r.returncode: return 'failed: ' + r.stderr[:300]
    return sorted([plain(v) for v in x] for x in list(csv.reader(io.StringIO('\n'.join(l for l in r.stdout.split('\n') if not l.startswith('time_us')))))[1:] if x)


bad = refused = empty = 0
for i in range(N):
    q = query()
    try: want = sorted([plain(v) for v in x] for x in C.execute(q).fetchall())
    except duckdb.Error as e: want = None
    if want == [] : empty += 1
    for more in [], ['--without', 'keys,apart']:
        got = ice(q, *more)
        # Whether an error in a condition is met depends on the order in which rows are asked.
        if want is None: refused += not more; continue
        if got != want: bad += 1; print('BAD', more, q, '\n  got ', str(got)[:300], '\n  want', str(want)[:300], flush=True)
T1 = f"with t as (select cast(timestamptz '2026-01-20 03:30:00+00' at time zone 'America/New_York' as date) as today)"
for q, most in [(f"{T1} select max(today), count(*) from solid s, t where s.day >= t.today - 3 and s.day < t.today union all select today, 0 from t", 2),
                (f"{T1} select count(*) from solid s join lone w on s.k = w.b and s.day >= (select today from t) - 3 and s.day < (select today from t)", 2),
                ("with t as (select max(day) - 9 a from solid) select count(*) from solid s, t where s.day >= t.a - 3 and s.day < t.a", 2),
                ("with t as (select max(day) - 9 a, min(day) b from solid) select count(*) from solid s, t where s.day = t.a or s.day = t.b", 2),
                ("select w.i, count(s.x) from generate_series(1, 3) w(i) left join solid s on s.day >= date '2026-01-10' + w.i::int and s.day < date '2026-01-11' + w.i::int group by 1", 3)]:
    out = subprocess.run([BIN, '--folder', T + '/lake', 'explain analyze ' + q], capture_output=True, text=True).stdout
    seen = [int(m[1]) for m in re.finditer(r' of 12 files', out) for m in [re.search(r'(\d+)$', out[:m.start()])]]
    if min(seen or [99]) > most: bad += 1; print('BAD opens', seen, 'files, not', most, q)
E = "with c as (select timestamptz '2026-08-20 03:30:00+00' as e)"
D = "with c as (select cast(timestamptz '2026-08-20 03:30:00+00' at time zone 'America/New_York' as date) as d)"
zone = lambda v: f"cast(cast({v} as varchar) || ' 00:00:00 UTC' as timestamptz)"
for q, most in [(f"{E} select (select e from c), count(*), sum(x) from months s, c where s.tz >= e - interval '60 days' and s.tz < e", 3),
                (f"{D} select (select d from c), count(*), sum(x) from months s, c where s.tz >= {zone('d - 16')} and s.tz < {zone('d')}", 1),
                (f"with c as (select max(tz) - interval '100 days' as e from months) select max(e), count(*), sum(x) from months s, c where s.tz >= e - interval '20 days' and s.tz < e", 3)]:
    want = C.execute(q).fetchone()[1:]
    got = ice(q)
    if [x[1:] for x in got] != [[plain(v) for v in want]]: bad += 1; print('BAD', q, got, want)
    out = subprocess.run([BIN, '--folder', T + '/lake', '--stats', q], capture_output=True, text=True).stderr
    scans = [[int(v) for v in m] for m in re.findall(r'months: ScanStats { files: (\d+), files_pruned: \d+, manifests: (\d+)', out)]
    if not scans or min(scans)[0] > most or min(scans)[1] > most: bad += 1; print('BAD opens', scans, 'files and manifests, not', most, q)
print(f'{seed}: {N} queries, {refused} refused by DuckDB, {empty} without rows, {bad} bad')
shutil.rmtree(T)
sys.exit(bad > 0)
