# ranges.py BIN SEED N: random filters on functions of a column (AT TIME ZONE, casts and parts of it, time_bucket, epochs, distances, cases of
# text, ILIKE) and joins on them, against DuckDB, over Iceberg tables of small files whose times lie around changes of clocks. Some run in a
# session of another zone. Then checks that filters of each kind open only files near their matches. For pkg/engine/clock_span.blood
# and text_shape.blood. Needs duckdb, pyarrow and pyiceberg.
import csv, datetime as dt, io, os, random, re, shutil, subprocess, sys, tempfile
import duckdb, pyarrow as pa
from pyiceberg.catalog.memory import InMemoryCatalog
from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.transforms import DayTransform, TruncateTransform
from pyiceberg.types import *

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-functions-')
cat = InMemoryCatalog('t', warehouse=f'file://{T}/lake')
cat.create_namespace('d')
C = duckdb.connect()
C.execute("set timezone = 'UTC'")
UTC = dt.timezone.utc
# Whole and half hours, both halves of the earth, a day that never came, and daylight saving that runs backwards.
ZONES = ['America/New_York', 'Europe/Berlin', 'Australia/Lord_Howe', 'Asia/Kolkata', 'Pacific/Apia', 'Africa/Casablanca', 'America/St_Johns', 'Europe/Dublin', 'Pacific/Chatham', 'UTC']
ZONES += R.sample([r[0] for r in C.execute("select name from pg_timezone_names() where name like '%/%' order by 1").fetchall()], 4)
S = Schema(NestedField(1, 'tz', TimestamptzType()), NestedField(2, 'ts', TimestampType()), NestedField(3, 'ms', LongType()), NestedField(4, 'es', LongType()), NestedField(5, 's', StringType()), NestedField(6, 'd', DateType()))
CHANGES = [dt.datetime(2026, 3, 8, 7), dt.datetime(2026, 11, 1, 6), dt.datetime(2026, 3, 29, 1), dt.datetime(2026, 10, 25, 1), dt.datetime(2026, 4, 4, 15), dt.datetime(2026, 10, 3, 15), dt.datetime(2011, 12, 30, 10), dt.datetime(1969, 12, 31, 23)]
WORDS = ['evt_', 'EVT_', 'Evt_', 'ev\u212a', '\u017fet', 'kilo', 'KILO', 'été', 'ÉTÉ', 'i\u0130', '']


def moment(i):
    return CHANGES[i % 8] + dt.timedelta(hours=(i // 8 - 3) * 13) + dt.timedelta(minutes=R.choice([1, 15, 30]) * R.randrange(27), microseconds=R.choice([0, 0, 1, 999999]))


def rows(i):
    w, out = WORDS[i % len(WORDS)], []
    for _ in range(40):
        t = moment(i)
        e = round((t - dt.datetime(1970, 1, 1)).total_seconds() * 1000)
        r = [t.replace(tzinfo=UTC), t, e, e // 1000, f'{w}{i // 11}{R.choice("aAkK0")}', t.date()]
        out.append([None if R.random() < .05 else v for v in r])
    return out


A = S.as_arrow()
FILES = 56
data = [pa.table({f.name: pa.array([r[k] for r in rs], f.type) for k, f in enumerate(A)}, schema=A) for rs in map(rows, range(FILES))]
for name, spec in ('plain', PartitionSpec()), ('days', PartitionSpec(PartitionField(1, 1000, DayTransform(), 'day'))), ('words', PartitionSpec(PartitionField(5, 1000, TruncateTransform(3), 'w'))):
    t = cat.create_table(f'd.{name}', S, location=f'file://{T}/lake/{name}', partition_spec=spec)
    for p in data if name == 'plain' else [pa.concat_tables(data[i:i + 8]) for i in range(0, FILES, 8)]: t.append(p)
    m = f'{T}/lake/{name}/metadata/'
    shutil.copy(t.metadata_location.replace('file://', ''), m + 'v1.metadata.json')
    open(m + 'version-hint.text', 'w').write('1')
    C.register(name + '_arrow', pa.concat_tables([p.append_column('f', pa.array([i] * 40)) for i, p in enumerate(data)]))
    C.execute(f'create table {name} as from {name}_arrow')


def near(): return moment(R.randrange(FILES))
def stamp(): return f"timestamp '{near().replace(microsecond=0)}'"
def op(): return R.choice(['=', '<', '<=', '>', '>=', '<>'])


def clock():
    """What clocks somewhere show, or the moment when they show something."""
    k = R.randrange(4)
    if k == 0: return f"(ts at time zone '{R.choice(ZONES)}') at time zone '{R.choice(ZONES)}'"
    return f"(tz at time zone '{R.choice(ZONES)}')"


def test(d=0):
    k, z = R.randrange(22 if d < 2 else 17), R.choice(ZONES)
    u = R.choice(['day', 'day', 'hour', 'week', 'month', 'minute'])
    if k == 0: return f"{clock()} {op()} {stamp()}"
    if k in (1, 2): return f"{clock()}::date {R.choice(['=', '=', op()])} date '{near().date()}'"
    if k == 3: return f"date_trunc('{u}', {clock()}) {op()} date_trunc('{u}', {stamp()})"
    if k == 4: return f"{clock()}::date in (date '{near().date()}', date '{near().date()}')"
    if k == 5: return f"{clock()} between {stamp()} and {stamp()} + interval {R.randrange(1, 90)} hour"
    if k == 6: return f"tz {op()} {stamp()} at time zone '{z}'"
    if k == 7: return f"(ts at time zone '{z}') {op()} timestamptz '{near().replace(microsecond=0)}+00'"
    if k == 8: return f"date_trunc('{u}', {clock()}) at time zone '{z}' {op()} {stamp()} at time zone '{z}'"
    if k == 9:
        w = R.choice(['1 day', '1 hour', '15 minute', '7 day', '1 month', '3 month'])
        return f"time_bucket(interval '{w}', {R.choice(['ts', clock()])}{R.choice(['', '', ', ' + stamp()])}) {op()} time_bucket(interval '{w}', {stamp()})"
    if k == 10: return R.choice([f"epoch_ms(ms) {op()} {stamp()}", f"epoch_ms(ms)::date = date '{near().date()}'", f"to_timestamp(es) {op()} {stamp()} at time zone 'UTC'", f"epoch_ms(tz) {op()} epoch_ms({stamp()})"])
    if k == 11: return f"date_{R.choice(['diff', 'sub'])}('{u}', {R.choice([f'ts, {stamp()}', f'{stamp()}, ts'])}) {op()} {R.randrange(-2, 3)}"
    if k == 12: return f"tz::date {op()} date '{near().date()}'"
    if k == 13: return f"date_trunc('{u}', tz) {op()} {stamp()}"
    if k in (14, 15, 16):
        w = f'{R.choice(WORDS)}{R.randrange(6)}{R.choice("aAkK0")}'
        f = R.choice(['lower(s)', 'upper(s)', "lower(coalesce(s, ''))", 'upper(lower(s))', 's'])
        v = R.choice([str.lower, str.upper, str])(w).replace("i\u0307", 'i')
        cut = v[:R.randrange(len(v) + 1)]
        like = ''.join(R.choice([c, c, c, '_']) for c in cut)
        return R.choice([f"{f} = '{v}'", f"{f} in ('{v}', '{cut}')", f"starts_with({f}, '{cut}')", f"{f} like '{like}%'", f"{f} ilike '{like}%'", f"{f} {R.choice(['', 'not '])}ilike '{v}'", f"{f} not like '{like}%'"])
    return f'({test(d + 1)} {R.choice(["and", "and", "or"])} {test(d + 1)})' if k < 21 else f'not ({test(d + 1)})'


def query():
    t = R.choice(['plain', 'days', 'words'])
    if R.random() < .25:
        # Ranges that only the other side of a join has.
        z = R.choice(ZONES)
        on = R.choice([f"(a.tz at time zone '{z}')::date = b.d", f"a.tz >= b.ts at time zone '{z}' and a.tz < (b.ts + interval 1 day) at time zone '{z}'", f"date_trunc('hour', a.tz at time zone '{z}') = date_trunc('hour', b.ts)", "epoch_ms(a.ms)::date = b.d", "time_bucket(interval 1 day, a.ts) = b.d::timestamp"])
        return f"select count(*), min(a.tz)::varchar, max(a.s) from {t} a join (select distinct d, date_trunc('minute', ts) as ts from plain where ts between {stamp()} and {stamp()} + interval 9 hour) b on {on}"
    return f'select count(*), min(epoch_us(tz)), max(epoch_us(ts)), sum(ms), max(s) from {t} where {test()}'


def plain(v): return 'NULL' if v is None or v == 'NULL' else str(v)


def ice(q, zone):
    r = subprocess.run([BIN, '--no-init', '--folder', T + '/lake', f"set timezone = '{zone}'; {q}"], capture_output=True, text=True, timeout=60)
    if r.returncode: return 'failed: ' + r.stderr[:300]
    return [plain(v) for v in [x for x in csv.reader(io.StringIO(r.stdout)) if x and not x[0].startswith('time_us')][-1]]


bad = refused = none = 0
for i in range(N):
    q, zone = query(), R.choice(['UTC', 'UTC', R.choice(ZONES)])
    C.execute(f"set timezone = '{zone}'")
    try: want = [plain(v) for v in C.execute(q).fetchone()]
    except duckdb.Error: refused += 1; continue
    none += want[0] == '0'
    got = ice(q, zone)
    if got != want: bad += 1; print('BAD', zone, q, '\n  got ', got, '\n  want', want, flush=True)
C.execute("set timezone = 'UTC'")
ny = "tz at time zone 'America/New_York'"
for cond in [f"({ny})::date = date '2026-11-01'", f"{ny} between timestamp '2026-11-01 01:00' and timestamp '2026-11-01 02:00'", f"date_trunc('day', {ny}) = timestamp '2026-03-08'", f"time_bucket(interval 1 day, {ny}) = timestamp '2026-03-08'",
             "ts at time zone 'Asia/Kolkata' < timestamptz '1970-01-01 00:00+00'", "epoch_ms(ms)::date = date '2026-11-01'", "to_timestamp(es) < timestamptz '1970-01-01 00:00+00'", "date_diff('day', ts, timestamp '2026-11-01') = 0",
             "lower(s) = 'kilo2a'", "s ilike 'kilo2%'", "upper(s) in ('KILO0A', 'KILO1A')", "s like 'evt_1_'", "starts_with(lower(s), 'evt_1')"]:
    want = C.execute(f"select count(distinct f) from plain where {cond}").fetchone()[0]
    out = subprocess.run([BIN, '--no-init', '--folder', T + '/lake', f'explain analyze select count(*) from plain where {cond}'], capture_output=True, text=True).stdout
    m = re.search(rf'(\d+) of {FILES} files', out)
    # The files on either side of a change may be opened too.
    if m and int(m[1]) > want + 4 or not m and 'files' not in out: bad += 1; print('BAD opens', m and m[1], 'files, and', want, 'have matches:', cond)
print(f'{seed}: {N} queries, {refused} refused by DuckDB, {none} without rows, {bad} bad')
shutil.rmtree(T)
sys.exit(bad > 0)
