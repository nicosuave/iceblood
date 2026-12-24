"""fan_out_speed.py BIN...: a join that turns each row of one row group into 200, as a branch of UNION ALL, in each build and in DuckDB.

The planner expects 33 times fewer rows. Makes its files in a temporary directory (10 MB). Prints medians of nine runs in one process
without the first, in milliseconds, and fails where the answers differ."""
import re
import statistics
import subprocess
import sys
import tempfile
import time

import duckdb

RUNS = 10
FEW = "(select * from '{d}/few.parquet' where label like 'd%' and label like '%d%' and label <> 'x' and nr * 2 >= 0 and nr + k >= 0) f"
QUERIES = {
    'one branch multiplies': f"select b, k2, count(*) n, sum(v) x from (select a, k k2, v, nr from '{{d}}/s.parquet' s join {FEW} using (k) "
                             "union all select a, k, v, 1 from '{d}/more.parquet') u join '{d}/one.parquet' o using (a) group by b, k2",
    'with a text key': f"select b, who, count(*) n, sum(v) x from (select a, who, v, nr from '{{d}}/s.parquet' s join {FEW} using (k) "
                       "union all select a, who, v, 1 from '{d}/more.parquet') u join '{d}/one.parquet' o using (a) group by b, who",
}

with tempfile.TemporaryDirectory() as d:
    con = duckdb.connect()
    for name, rows in [('s', 100_000), ('more', 600_000)]:
        con.execute(f"""copy (select (hash(i, 1) % 200000)::bigint a, (hash(i, 2) % 40)::int k, 'user-' || hash(i, 3) % 50 who, (hash(i, 4) % 1000)::int v
            from range({rows}) r(i)) to '{d}/{name}.parquet' (format parquet, row_group_size 200000)""")
    con.execute(f"copy (select (i % 40)::int k, i nr, 'd' || i % 30 label from range(8000) r(i)) to '{d}/few.parquet' (format parquet)")
    con.execute(f"copy (select i a, (hash(i) % 5000)::bigint b from range(200000) r(i)) to '{d}/one.parquet' (format parquet)")
    for name, query in QUERIES.items():
        q = f'select count(*), sum(n), sum(x) from ({query}) z'.format(d=d)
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
