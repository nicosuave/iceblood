"""Seconds and peak memory of a COPY of a window function over 2M rows of 600 bytes that don't fit in memory, for builds and DuckDB, and
whether they wrote the same rows. Needs 6 GB of disk.

    python3 write_window.py [--memory 2000] [--workers 4] [--rounds 2] path/to/iceblood ..
"""

import argparse
import os
import subprocess
import sys
import tempfile
import time

import duckdb

ROWS = 2_000_000
WIDE = f"""select i, hash(i // 12) % {ROWS // 12} g, {', '.join(f"md5((i * {k + 3})::varchar) || md5((i + {k})::varchar) w{k}" for k in range(9))} from range({ROWS}) r(i)"""
# Runs a command and says what it took at most, in MB.
PEAK = "import resource, subprocess, sys; r = subprocess.run(sys.argv[1:], stdout=subprocess.DEVNULL); print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024); sys.exit(r.returncode)"
DUCK = "import duckdb, sys; c = duckdb.connect(); c.execute(f\"set threads = {sys.argv[2]}; set memory_limit = '{sys.argv[3]}MB'; set temp_directory = '{sys.argv[4]}/duckdb'\"); c.execute(sys.argv[1])"

a = argparse.ArgumentParser()
a.add_argument("--memory", type=int, default=2000)
a.add_argument("--workers", type=int, default=4)
a.add_argument("--rounds", type=int, default=2)
a.add_argument("builds", nargs="+")
a = a.parse_args()
with tempfile.TemporaryDirectory() as d:
    duckdb.execute(f"copy ({WIDE}) to '{d}/wide.parquet'")
    s = f"copy (select *, row_number() over (partition by g order by i) n from '{d}/wide.parquet') to '{d}/out.parquet' (format parquet)"
    sides = [(b, [os.path.abspath(b), "--no-init", "--workers", str(a.workers), "--memory", str(a.memory), "--temp", d, s]) for b in a.builds]
    sides.append(("DuckDB", [sys.executable, "-c", DUCK, s, str(a.workers), str(a.memory), d]))
    seen = set()
    for _ in range(a.rounds):
        for name, command in sides:
            began = time.time()
            peak = subprocess.run([sys.executable, "-c", PEAK, *command], capture_output=True, text=True, check=True).stdout.strip()
            took = time.time() - began
            seen.add(duckdb.execute(f"select count(*), sum(hash(i, n, w0, w8)::hugeint) from '{d}/out.parquet'").fetchone())
            os.remove(f"{d}/out.parquet")
            print(f"{took:6.1f} s  {peak:>6} MB  {name}", flush=True)
    print("same rows" if len(seen) == 1 else f"WRONG {seen}")
    sys.exit(len(seen) > 1)
