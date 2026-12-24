"""AT TIME ZONE against DuckDB, whose rules come with ICU.

usage: clocks.py ICEBLOOD [SEED ZONES]
For ZONES of DuckDB's time zones, or all: finds every change of their offset from 1840 to 2140 with DuckDB, and compares what clocks
show a second before and after each, which moments those clock times mean, also inside the hours that are skipped or repeated,
and random moments up to the year 9999."""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN = sys.argv[1]
seed, count = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else (1, 10000)
C = duckdb.connect()
C.execute("set timezone = 'UTC'")
names = [r[0] for r in C.execute('select name from pg_timezone_names() order by 1').fetchall()]
random.seed(seed)
names = sorted(random.sample(names, min(count, len(names))))
C.execute('create table z as select unnest(?::varchar[]) as z', [names])
C.execute("""create table a as select z, s, epoch(timezone(z, to_timestamp(s)))::bigint - s as o
             from z, (select unnest(range(-4102444800, 5364662400, 604800 * 2)) as s)""")
C.execute('create table t as select z, p as lo, s as hi, q as o from (select *, lag(s) over w as p, lag(o) over w as q from a window w as (partition by z order by s)) where q != o')
for _ in range(21):
    C.execute('''create or replace table t as select z, if(same, mid, lo) as lo, if(same, hi, mid) as hi, o from
                 (select *, epoch(timezone(z, to_timestamp(mid)))::bigint - mid = o as same from (select *, (lo + hi) // 2 as mid from t))''')
D = tempfile.mkdtemp()
f = os.path.join(D, 't.parquet').replace('\\', '/')
C.execute(f"""copy (select z, make_timestamp(s * 1000000 + u) as t from (
    select z, hi + d as s, 0 as u from t, (select unnest([-90000, -7200, -3600, -1800, -1, 0, 1, 1800, 3599, 3600, 7200, 90000]) as d)
    union all select z, (hash(z, i) % 257000000000)::bigint - 4000000000, (hash(i) % 1000000)::bigint from z, range(20) r(i))) to '{f}'""")
q = f"select z, t, timezone(z, t) as w, timezone(z, t at time zone 'UTC') as s from '{f}'"
ours = subprocess.run([BIN, f"copy ({q}) to '{D}/o.parquet'"], capture_output=True, text=True)
if ours.returncode: sys.exit('refused: ' + ours.stderr)
bad = C.execute(f"with d as ({q}), o as (from '{D}/o.parquet') select z, t, count(*) from ((from d except all from o) union all (from o except all from d)) group by all order by all").fetchall()
for b in bad[:15]:
    print('DIFFERENT', b, *[C.execute(f'select w, s from {x} where z = ? and t = ?', b[:2]).fetchall() for x in (f'({q})', f"'{D}/o.parquet'")])
print(f'clocks {len(names)} zones, {C.execute("select count(*) from t").fetchone()[0]} changes, bad {len(bad)} in {len(set(b[0] for b in bad))} zones')
sys.exit(len(bad) > 0)
