"""heavy_first_speed.py BIN...: distinct aggregates of 1.2 million small groups, where a few heavy groups come first, in each build and DuckDB.

The heavy groups make a worker move its pairs to the shared tables of `DistinctSets`, and the rest shows that they were better left alone.
Makes 12 million rows as Parquet in a temporary directory (about 700 MB). Prints medians of five runs in one process without the first, in
milliseconds, and fails where the answers differ."""
import re
import statistics
import subprocess
import sys
import tempfile
import time

import duckdb

RUNS = 6
QUERIES = {
    'two integers': 'select k, count(distinct a) c, count(distinct b) d, sum(v) from {t} group by k',
    'a UUID and an integer': 'select k, count(distinct u) c, count(distinct b) d, min(v) from {t} group by k',
}

with tempfile.TemporaryDirectory() as d:
    path = f'{d}/early.parquet'
    con = duckdb.connect()
    con.execute(f"""copy (select case when i % 1000000 < 100000 and i < 4000000 then i % 3 else 3 + hash(i, 1) % 1200000 end::bigint k,
        (hash(i, 2) % 1000000000)::bigint a, (hash(i, 3) % 5000000)::bigint b, cast(md5('u' || hash(i, 4) % 4000000) as uuid)::varchar u,
        (i % 1000)::bigint v from range(12000000) r(i)) to '{path}' (format parquet, row_group_size 250000)""")
    con.execute('set parquet_metadata_cache = true')
    for name, query in QUERIES.items():
        q = f"select count(*) n, sum(c) c, sum(d) d, max(c) m from ({query})".format(t=f"'{path}'")
        times = []
        for _ in range(RUNS):
            start = time.perf_counter()
            want = ','.join(map(str, con.execute(q).fetchone()))
            times.append((time.perf_counter() - start) * 1000)
        line = f'{name:24} DuckDB {statistics.median(times[1:]):6.0f} ms'
        for binary in sys.argv[1:]:
            r = subprocess.run([binary, '--no-init', '--repeat', str(RUNS), q], capture_output=True, text=True)
            took = [int(t) / 1000 for t in re.findall(r'time_us=(\d+)', r.stdout + r.stderr)]
            if want not in r.stdout: sys.exit(f'{binary}, {name}: {r.stdout}{r.stderr[:500]}, not {want}')
            line += f'   {binary} {statistics.median(took[1:]):6.0f} ms'
        print(line, flush=True)
