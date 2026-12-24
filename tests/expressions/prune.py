# prune.py BINARY [REGEX]: row groups that each predicate leaves to read, iceblood against DuckDB, on 300,000 rows sorted by time in 30 row groups.
import duckdb, os, re, subprocess, sys, tempfile

BINARY, ONLY = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ''
FILE = os.path.join(tempfile.gettempdir(), 'iceblood-prune.parquet')
con = duckdb.connect()
con.execute("SET timezone='UTC'; SET threads=4")
if not os.path.exists(FILE):
    con.execute(f"""COPY (SELECT t AS ts, t::TIMESTAMPTZ AS tz, epoch_ms(t) AS ems, epoch(t)::BIGINT AS es, strftime(t, '%Y-%m-%d') AS ds,
        strftime(t, '%Y-%m-%dT%H:%M:%SZ') AS iso, printf('evt_%06d', i // 1000) AS ev, printf('Evt_%06d', i // 1000) AS mixed
        FROM (SELECT i, TIMESTAMP '2026-01-01' + to_microseconds(i * 17231007) AS t FROM range(300000) r(i)) ORDER BY i)
        TO '{FILE}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 10240)""")
CASES = """ts >= TIMESTAMP '2026-01-02' AND ts < TIMESTAMP '2026-01-03'
ts::DATE = '2026-01-02'
date_trunc('day', ts) = '2026-01-02'
time_bucket(INTERVAL 1 DAY, ts) = TIMESTAMP '2026-01-02'
date_diff('day', ts, TIMESTAMP '2026-01-02') = 0
strftime(ts, '%Y-%m-%d') = '2026-01-02'
strftime(ts, '%Y-%m') = '2026-01'
ts::VARCHAR LIKE '2026-01-02%'
year(ts) = 2026 AND month(ts) = 2
tz >= TIMESTAMPTZ '2026-01-02 00:00+00' AND tz < TIMESTAMPTZ '2026-01-03 00:00+00'
(tz AT TIME ZONE 'America/New_York')::DATE = '2026-01-02'
date_trunc('day', tz AT TIME ZONE 'America/New_York') = TIMESTAMP '2026-01-02'
tz AT TIME ZONE 'America/New_York' < TIMESTAMP '2026-01-02'
timezone('America/New_York', tz)::DATE = '2026-01-02'
to_timestamp(es) >= TIMESTAMPTZ '2026-02-20 00:00+00'
to_timestamp(es)::DATE = '2026-01-02'
epoch_ms(ems)::DATE = '2026-01-02'
make_timestamp(es * 1000000)::DATE = '2026-01-02'
ds = '2026-01-02'
ds::DATE = '2026-01-02'
strptime(ds, '%Y-%m-%d') = TIMESTAMP '2026-01-02'
iso::TIMESTAMP < TIMESTAMP '2026-01-02'
ev = 'evt_000100'
coalesce(ev, '') = 'evt_000100'
lower(ev) = 'evt_000100'
lower(coalesce(mixed, '')) = 'evt_000100'
ev LIKE 'evt_0001%'
mixed ILIKE 'evt_0001%'
regexp_matches(ev, '^evt_0001')
regexp_matches(lower(mixed), '^evt_0001')
regexp_matches(ev, '^(evt_0001|evt_0002)')
regexp_full_match(ev, 'evt_000100|evt_000200')
ev IN ('evt_000100', 'evt_000200')
upper(ev) IN ('EVT_000100', 'EVT_000200')
substr(ev, 1, 8) = 'evt_0001'
left(ev, 8) = 'evt_0001'""".split('\n')
print(f"{'predicate':86} {'iceblood':>8} {'DuckDB':>7}   row groups read of 30")
for case in CASES:
    if ONLY and not re.search(ONLY, case): continue
    q = f"SELECT count(*) FROM '{FILE}' WHERE {case}"
    ours = subprocess.run([BINARY, '--no-init', "SET timezone='UTC'; EXPLAIN ANALYZE " + q], capture_output=True, text=True)
    text = ours.stdout + ours.stderr
    m = re.search(r'(\d+) of 30 row groups', text)
    a = m[1] if m else ('0' if 'row groups' in text or '0 of 1 files' in text else '?')
    try:
        plan = con.execute('EXPLAIN ANALYZE ' + q).fetchall()[0][1]
        m = re.search(r'Row Groups Scanned: (\d+)', plan); b = m[1] if m else '?'
    except Exception as e: b = 'error'
    x = subprocess.run([BINARY, '--no-init', "SET timezone='UTC'; " + q], capture_output=True, text=True).stdout.strip().split('\n')[-1]
    try: y = str(con.execute(q).fetchall()[0][0])
    except Exception: y = 'error'
    print(f"{case:86} {a:>8} {b:>7}   {x + ' rows' if x == y else 'DIFFER ' + x + ' ' + y}", flush=True)
