"""against_duckdb.py BIN LAKE TABLES QUERIES: the best of four runs of each QUERIES/*.sql in iceblood and DuckDB.

LAKE is a folder of Iceberg tables, TABLES the names of those to read, with commas. DuckDB gets views over the
tables' own data files, as many threads as there are cores, and its cache of Parquet footers. Its time leaves out
starting up, which iceblood's includes."""
import glob
import os
import subprocess
import sys
import time

import duckdb

binary, lake, tables, queries = sys.argv[1:]
c = duckdb.connect()
c.execute(f"set threads={os.cpu_count()}")
c.execute("set parquet_metadata_cache=true")
for t in tables.split(','):
    c.execute(f"create view {t} as from '{lake}/{t}/data/**/*.parquet'")
for f in sorted(glob.glob(f'{queries}/*.sql')):
    text = open(f).read()
    ours, theirs = [], []
    for _ in range(4):
        start = time.time()
        c.execute(text).fetchall()
        theirs.append(time.time() - start)
        start = time.time()
        subprocess.run([binary, '--folder', lake, '--file', f], capture_output=True, check=True)
        ours.append(time.time() - start)
    print(f'{os.path.basename(f)}: iceblood {min(ours) * 1000:.0f} ms, DuckDB {min(theirs) * 1000:.0f} ms', flush=True)
