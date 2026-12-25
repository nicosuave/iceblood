"""distinct_texts_speed.py BIN...: count(DISTINCT text) without GROUP BY, in each build and DuckDB.

10 million rows as Parquet in a temporary directory (about 600 MB): search phrases of which 5 in 6 are empty, the same in dictionary pages,
texts that come 4 times, and texts that are all different. Prints medians of seven runs in one process without the first two, in milliseconds, and fails where the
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
    '5 in 6 empty': 'select count(distinct phrase) from {t}',
    'in a dictionary': 'select count(distinct phrase) from {d}',
    '4 rows a text': 'select count(distinct often) from {t}',
    'all different': 'select count(distinct once) from {t}',
}

with tempfile.TemporaryDirectory() as d:
    path = f'{d}/texts.parquet'
    con = duckdb.connect()
    con.execute(f"""copy (select case when hash(i, 1) % 6 > 0 then '' else 'how to find ' || hash(i, 2) % 1200000 || ' online' end phrase,
        'visitor-' || hash(i, 3) % 2500000 often, 'request-' || hash(i, 4) once from range(10000000) r(i)) to '{path}' (format parquet, row_group_size 500000, dictionary_size_limit 1)""")
    dictionary = f'{d}/dictionary.parquet'
    con.execute(f"copy (select phrase from '{path}') to '{dictionary}' (format parquet, row_group_size 500000, dictionary_size_limit 500000)")
    con.execute('set parquet_metadata_cache = true')
    for name, query in QUERIES.items():
        q = query.format(t=f"'{path}'", d=f"'{dictionary}'")
        times = []
        for _ in range(RUNS):
            start = time.perf_counter()
            want = str(con.execute(q).fetchone()[0])
            times.append((time.perf_counter() - start) * 1000)
        line = f'{name:15} DuckDB {statistics.median(times[2:]):6.0f}'
        for binary in sys.argv[1:]:
            r = subprocess.run([binary, '--no-init', '--repeat', str(RUNS), q], capture_output=True, text=True)
            took = [int(t) / 1000 for t in re.findall(r'time_us=(\d+)', r.stdout + r.stderr)]
            if want not in r.stdout.split(): sys.exit(f'{binary}, {name}: {r.stdout}{r.stderr[:500]}, not {want}')
            line += f'   {binary} {statistics.median(took[2:]):6.0f}'
        print(line, flush=True)
