"""distinct_numbers_speed.py BIN...: count(DISTINCT number) without GROUP BY and by 200 groups, in each build and DuckDB.

20 million rows as Parquet in a temporary directory (about 800 MB): integers in runs of 4 equal ones, integers that come 4 times far apart,
and unique UUIDs as text. Prints medians of seven runs in one process without the first two, in milliseconds, and fails where the
counts differ."""
import re
import statistics
import subprocess
import sys
import tempfile
import time

import duckdb

RUNS = 9
QUERIES = {
    'runs of 4': 'select count(distinct near) from {t}',
    'runs of 4, 200 groups': 'select sum(c) from (select g, count(distinct near) c from {t} group by g)',
    '4 rows, far apart': 'select count(distinct far) from {t}',
    'unique UUIDs': 'select count(distinct id) from {t}',
}

with tempfile.TemporaryDirectory() as d:
    path = f'{d}/numbers.parquet'
    con = duckdb.connect()
    con.execute(f"""copy (select (hash(i // 4, 1) >> 1)::bigint near, (hash(i // 4, 2) % 200)::int g, (hash(i % 5000000, 3) >> 1)::bigint far,
        cast(md5('o' || i) as uuid)::varchar id from range(20000000) r(i)) to '{path}' (format parquet, row_group_size 500000)""")
    con.execute('set parquet_metadata_cache = true')
    for name, query in QUERIES.items():
        q = query.format(t=f"'{path}'")
        times = []
        for _ in range(RUNS):
            start = time.perf_counter()
            want = str(con.execute(q).fetchone()[0])
            times.append((time.perf_counter() - start) * 1000)
        line = f'{name:22} DuckDB {statistics.median(times[2:]):6.0f}'
        for binary in sys.argv[1:]:
            r = subprocess.run([binary, '--no-init', '--repeat', str(RUNS), q], capture_output=True, text=True)
            took = [int(t) / 1000 for t in re.findall(r'time_us=(\d+)', r.stdout + r.stderr)]
            if want not in r.stdout.split(): sys.exit(f'{binary}, {name}: {r.stdout}{r.stderr[:500]}, not {want}')
            line += f'   {binary} {statistics.median(took[2:]):6.0f}'
        print(line, flush=True)
