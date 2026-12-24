"""repeated_values_speed.py BIN...: count(DISTINCT) over values that repeat 5 to 8 times, far apart in a file of 16M rows, in each build
and in DuckDB. Makes the file in a temporary directory (400 MB). Prints warm medians of four runs in one process, in milliseconds, and
the peak RSS of each build's process. Fails where the answers differ."""
import re
import statistics
import subprocess
import sys
import tempfile
import time

import duckdb

RUNS = 5
COLUMNS = {'integers': 'u', 'skewed integers': 's', 'texts of 20 bytes': 't', 'texts of 37 bytes': 'l'}
PEAK = "import resource, subprocess, sys; subprocess.run(sys.argv[1:]); print('peak', resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)"

with tempfile.TemporaryDirectory() as d:
    con = duckdb.connect()
    con.execute(f"""copy (select (hash(i, 1) % 3000000)::bigint * 7919 u, (hash(floor(3000000 * pow(random(), 4))::bigint, 2) >> 1)::bigint s,
        's' || hash(hash(i, 3) % 2500000) t, md5((hash(i, 4) % 2000000)::varchar) || '-abcd' l, (hash(i, 5) % 200)::int g
        from range(16000000) r(i)) to '{d}/r.parquet' (format parquet, row_group_size 250000)""")
    con.execute('set parquet_metadata_cache = true')
    for grouped in [False, True]:
        for name, c in COLUMNS.items():
            query = f"select count(distinct {c}) n from '{d}/r.parquet'"
            if grouped:
                query = f"select sum(n) from (select g, count(distinct {c}) n from '{d}/r.parquet' group by g)"
            times = []
            for _ in range(RUNS):
                start = time.perf_counter()
                want = con.execute(query).fetchone()[0]
                times.append((time.perf_counter() - start) * 1000)
            line = f"{name + (', 200 groups' if grouped else ''):32} DuckDB {statistics.median(times[1:]):5.0f}"
            for binary in sys.argv[1:]:
                r = subprocess.run([sys.executable, '-c', PEAK, binary, '--no-init', '--repeat', str(RUNS), query], capture_output=True, text=True)
                out = r.stdout + r.stderr
                if not re.search(rf'\b{want}\b', r.stdout):
                    sys.exit(f'{binary} differs from DuckDB, {want}: {query}\n{out[-500:]}')
                took = [int(x) / 1000 for x in re.findall(r'time_us=(\d+)', out)]
                line += f"   {binary.rsplit('/', 1)[-1]} {statistics.median(took[1:]):5.0f} ({int(re.findall(r'peak (\d+)', out)[0]) // 1024} MB)"
            print(line, flush=True)
