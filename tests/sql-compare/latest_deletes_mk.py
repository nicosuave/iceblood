"""latest_deletes_mk.py ICEBLOOD BUCKET QUERIES: three event tables with deletion vectors as Iceberg tables with s3:// paths, in BUCKET
of the simulated store (tests/remote/place.py), and queries in the folder QUERIES for the latest row and the number of rows of each on
one day, below UNION ALL. 12 files of 500,000 rows a table, 1 minute. Time them with tests/remote/remote.py. Needs fastavro."""
import os, shutil, subprocess, sys, tempfile
BIN, B, Q = sys.argv[1:4]
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE + '/../remote')
from place import DATA as OUT
os.makedirs(Q, exist_ok=True)
os.makedirs(OUT, exist_ok=True)
lake = tempfile.mkdtemp(prefix='latest-', dir=OUT)
sql = ''
for t in range(3):
    sql += f"create table e{t} (id bigint, kind varchar, ts timestamp, amount double) with ('format-version'='3');\n"
    for k in range(12):
        # Each file has two days, shuffled.
        sql += f"insert into e{t} select i, 'k' || (hash(i) % 5), timestamp '2025-01-01' + to_seconds({k * 172800} + (hash(i + {k}) % 172800)::bigint), (hash(i * 7) % 10000) / 100.0 from range(500000) r(i);\n"
    sql += f'delete from e{t} where id % 50 = {t};\n'
subprocess.run([BIN, '--folder', lake, sql], check=True, stdout=subprocess.DEVNULL)
subprocess.run([sys.executable, HERE + '/../remote/to_store.py', lake, OUT + B, f's3://{B}'], check=True)
shutil.rmtree(lake)
day = "ts >= timestamp '2025-01-23 12:00:00' and ts < timestamp '2025-01-24 12:00:00'"
part = lambda t, kind: f"select 'e{t}' as label, max(ts) latest, count(*) n from e{t} where {day}{kind}"
queries = {
    'a_two': f"{part(0, '')} union all {part(1, '')}",
    'b_three': ' union all '.join(part(t, " and kind = 'k1'") for t in range(3)),
    'c_one': part(0, " and kind = 'k1'"),
    # e1 is read for its last row, and again by joins that spare none of it.
    'd_twice': f"select (select max(ts) from e1) latest, count(*) n, sum(amount) a from e1 where {day} and (id in (select id from e0 where {day} and kind = 'k1') or kind = 'k2')",
}
for name, q in queries.items():
    with open(f'{Q}/{name}.sql', 'w') as f: f.write(q + '\n')
