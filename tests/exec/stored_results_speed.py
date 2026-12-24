"""stored_results_speed.py BIN...: CREATE TEMP TABLE AS and COPY of large results, in each build and in DuckDB.

Makes 5 million rows in a temporary directory (190 MB). Prints medians of four runs, in milliseconds, and fails where the rows that
were stored differ. The target of COPY is removed before each run: replacing a file has the disk flush it first."""
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time

import duckdb

QUERIES = {
    'all rows': "select * from '{d}/rows.parquet'",
    'nearly as many groups': "select id, k, max(x) m, count(*) n from '{d}/rows.parquet' group by id, k",
}
STATEMENTS = {
    'temp table': 'create or replace temp table z as {q}',
    'copy': "copy ({q}) to '{d}/out.parquet' (format parquet)",
    'copy uncompressed': "copy ({q}) to '{d}/out.parquet' (format parquet, compression uncompressed)",
}
SUMS = "select count(*), sum(hash(id) % 1000003), sum(k) from {t}"

with tempfile.TemporaryDirectory() as d:
    con = duckdb.connect()
    con.execute(f"""copy (select md5((hash(i) % 1500000)::varchar)::uuid::varchar id, (hash(i, 1) % 30)::int k, (hash(i, 2) % 100000) / 100.0 x,
        ['new', 'open', 'done'][1 + (hash(i, 3) % 3)::int] state from range(5000000) r(i)) to '{d}/rows.parquet' (format parquet, row_group_size 200000)""")
    out = f'{d}/out.parquet'
    for shape, query in QUERIES.items():
        for how, statement in STATEMENTS.items():
            q = statement.format(q=query.format(d=d), d=d)
            stored = 'z' if how == 'temp table' else f"'{out}'"

            def timed(run):
                times = []
                for _ in range(4):
                    if os.path.exists(out): os.remove(out)
                    times.append(run())
                return statistics.median(times)

            def in_duckdb():
                start = time.perf_counter()
                con.execute(q)
                return (time.perf_counter() - start) * 1000

            line = f'{shape:22} {how:18} DuckDB {timed(in_duckdb):6.0f} ms'
            want = con.execute(SUMS.format(t=stored)).fetchone()
            for binary in sys.argv[1:]:
                def in_build():
                    r = subprocess.run([binary, '--no-init', q], capture_output=True, text=True)
                    took = re.findall(r'time_us=(\d+)', r.stdout + r.stderr)
                    if not took: sys.exit(f'{binary}, {shape}, {how}: {r.stdout}{r.stderr[:500]}')
                    return int(took[-1]) / 1000

                line += f'   {binary} {timed(in_build):6.0f} ms'
                if how == 'temp table':
                    subprocess.run([binary, '--no-init', f"{q}; copy (select * from z) to '{out}' (format parquet)"], capture_output=True)
                got = con.execute(SUMS.format(t=f"'{out}'")).fetchone()
                if got != want: sys.exit(f'{binary}, {shape}, {how}: {got}, not {want}')
            print(line, flush=True)
