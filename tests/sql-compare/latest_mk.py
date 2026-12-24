"""latest_mk.py BUCKET QUERIES: two event tables as Iceberg tables with s3:// paths, in BUCKET of the simulated store
(tests/remote/place.py), and queries in the folder QUERIES for the latest rows of both: `max` of two timestamps per table, below
UNION ALL and alone. `t1` has 24 files, `t2` 12 files in each of 6 months, 14M rows together, 1 minute. Time them with
tests/remote/remote.py. Needs pyiceberg."""
import duckdb, os, shutil, sys
B, Q = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + '/../nested')
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.transforms import MonthTransform
from place import DATA as OUT
os.makedirs(OUT + B)
os.makedirs(Q, exist_ok=True)
cat = SqlCatalog('x', uri='sqlite:///:memory:', warehouse=f's3://{B}', **{'py-io-impl': 'mapio.MapIO'})
cat.create_namespace('m')
db = duckdb.connect()
db.execute('select setseed(0.5)').fetchall()


def table(name, typ, files, days, rows, by_month):
    """Each file has `days` days, shuffled, and `b_ts` is up to an hour after `a_ts`."""
    t = None
    for k in range(files):
        got = db.sql(f"""select i + {k * rows} id, 'k' || (random() * 5)::int kind, a_ts::{typ} a_ts, (a_ts + to_seconds((random() * 3600)::int))::{typ} b_ts, round(random() * 100, 2)::double amount, hash(i)::varchar note
            from (select i, timestamp '2025-01-01' + to_seconds((({k} + random()) * {days * 86400})::bigint) a_ts from range({rows}) r(i)) order by random()""").to_arrow_table()
        if t is None:
            t = cat.create_table(f'm.{name}', got.schema, location=f's3://{B}/{name}', properties={'write.parquet.compression-codec': 'zstd', 'write.parquet.row-group-limit': '100000'})
            if by_month:
                with t.update_spec() as u: u.add_field('a_ts', MonthTransform(), 'a_month')
        t.append(got)
    shutil.copy(OUT + cat.load_table(f'm.{name}').metadata_location[5:], f'{OUT}{B}/{name}/metadata/v1.metadata.json')
    with open(f'{OUT}{B}/{name}/metadata/version-hint.text', 'w') as f: f.write('1')


db.execute("set timezone = 'UTC'")
table('t1', 'timestamp', 24, 7, 250000, False)
table('t2', 'timestamptz', 72, 2.5, 110000, True)
LATE = "timestamp '2025-06-15'"
one = f"select 'x' as label, max(a_ts at time zone 'UTC') c1, max(b_ts at time zone 'UTC') c2 from (select * from t1) as t1 where a_ts >= {LATE} - interval '2 days' and kind = 'k1'"
two = "select 'y' as label, max(a_ts) c1, max(b_ts) c2 from (select * from t2) as t2 where kind = 'k2' and a_ts >= timestamptz '2025-06-25 00:00:00+00' - interval '2 days'"
queries = {
    'a_union': f'{one} union all {two}',
    'b_alone': two,
    'c_ends': "select min(a_ts) c1, max(a_ts) c2 from t2 where kind = 'k2'",
}
for name, sql in queries.items():
    with open(f'{Q}/{name}.sql', 'w') as f: f.write(sql + '\n')
