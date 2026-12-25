"""sparse_keys_speed.py BIN...: a semi join of 60 million rows with 5.7 or 13.5 million of 15 million keys, a fortieth of their range, in each build and DuckDB.

The shape of TPC-H Q4 at SF100: more keys than a Bloom filter for a scan may have, and rows in the order of their
key. Writes about 400 MB of Parquet to a temporary directory, runs each query four times in one process with 1 and 4 workers and without
the data cache, and prints medians without the first run in milliseconds. Fails where the results differ."""
import re
import statistics
import subprocess
import sys
import tempfile
import time

import duckdb

RUNS = 4
QUERIES = {
    'semi join': "select count(*), sum(v) from '{d}/b.parquet' b where v < {n} and exists (select 1 from '{d}/a.parquet' a where a.k = b.k and x < y)",
    'join': "select count(*), sum(x) from '{d}/a.parquet' a join '{d}/b.parquet' b using (k) where v < {n}",
}

with tempfile.TemporaryDirectory() as d:
    con = duckdb.connect()
    con.execute(f"copy (select (i // 4 * 40)::bigint k, (hash(i, 1) % 90)::int x, (hash(i, 2) % 120)::int y from range(60000000) r(i)) to '{d}/a.parquet' (row_group_size 250000)")
    con.execute(f"copy (select (i * 40)::bigint k, (hash(i, 3) % 100)::int v from range(15000000) r(i)) to '{d}/b.parquet' (row_group_size 250000)")
    for name, query in QUERIES.items():
        for share in (38, 90):
            q = query.format(d=d, n=share)
            for workers in (1, 4):
                con.execute(f'set threads = {workers}')
                times = []
                for _ in range(RUNS if workers > 1 else 2):
                    start = time.perf_counter()
                    want = ','.join(map(str, con.execute(q).fetchone()))
                    times.append((time.perf_counter() - start) * 1000)
                line = f'{name}, {share}% of the keys, {workers} workers: DuckDB {statistics.median(times[1:]):6.0f}'
                for binary in sys.argv[1:]:
                    p = subprocess.run([binary, '--no-init', '--workers', str(workers), '--cache-memory', '0', '--repeat', str(RUNS), q], capture_output=True, text=True)
                    took = [int(t) / 1000 for t in re.findall(r'time_us=(\d+)', p.stdout + p.stderr)]
                    if want not in p.stdout.split(): sys.exit(f'{binary}: {p.stdout}{p.stderr[:500]}, not {want}')
                    line += f'   {binary} {statistics.median(took[1:]):6.0f}'
                print(line, flush=True)
