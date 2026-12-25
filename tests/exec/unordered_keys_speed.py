"""unordered_keys_speed.py BIN...: set operations and joins on two integer keys in random order, and a full sort by a double and an id, in each build and DuckDB.

One table of 16 million rows, about 200 MB of Parquet in a temporary directory. Runs each query five times in one process without the data
cache, with 4 and 18 workers, and prints medians without the first run in milliseconds. DuckDB has 4 threads. Fails where the results differ."""
import re
import statistics
import subprocess
import sys
import tempfile
import time

import duckdb

RUNS = 5
QUERIES = {
    'intersect': 'select count(*) from (select k, g from t where q < 4 intersect select k, g from t where q > 7)',
    'except': 'select count(*) from (select k, g from t where q < 4 except select k, g from t where q > 7)',
    'semi join': 'select count(*) from t where exists (select 1 from t b where b.q < 4 and b.k = t.k and b.g = t.g)',
    'join': 'select count(*), sum(b.q) from t join (select * from t where q < 4) b on b.k = t.k and b.g = t.g',
    'sort': 'select sum(x) from (select i * row_number() over (order by p, i) % 7 x from t)',
}

with tempfile.TemporaryDirectory() as d:
    con = duckdb.connect()
    con.execute('set threads = 4')
    con.execute(f"""copy (select i, (hash(i, 1) % 1000000)::int k, (hash(i, 3) % 500)::int g, (1 + hash(i, 4) % 10)::int q, (hash(i, 5) % 1000000) / 100.0::double p
        from range(16000000) r(i)) to '{d}/t.parquet' (compression zstd, row_group_size 250000)""")
    for name, query in QUERIES.items():
        q = f"with t as (select * from '{d}/t.parquet') {query}"
        times = []
        for _ in range(4):
            start = time.perf_counter()
            want = ','.join(map(str, con.execute(q).fetchone()))
            times.append((time.perf_counter() - start) * 1000)
        line = f'{name:10} DuckDB {statistics.median(times[1:]):5.0f}'
        for workers in (4, 18):
            for binary in sys.argv[1:]:
                p = subprocess.run([binary, '--no-init', '--workers', str(workers), '--cache-memory', '0', '--repeat', str(RUNS), q], capture_output=True, text=True)
                took = [int(t) / 1000 for t in re.findall(r'time_us=(\d+)', p.stdout + p.stderr)]
                if want not in p.stdout.split(): sys.exit(f'{binary}: {p.stdout}{p.stderr[:500]}, not {want}')
                line += f'   {binary} ({workers}) {statistics.median(took[1:]):5.0f}'
        print(line, flush=True)
