"""pairs_first_speed.py BIN LAKE [OPTIONS...]: count(DISTINCT v) GROUP BY k with and without `pairs-first`, and in DuckDB.

LAKE is a folder with TPC-H's lineitem as an Iceberg table. DuckDB reads its data files. OPTIONS go to iceblood, such as
--memory 600. Prints the median of three runs in milliseconds and the peak memory of iceblood's process."""
import glob
import re
import statistics
import subprocess
import sys
import time

import duckdb

binary, lake, *options = sys.argv[1:]
con = duckdb.connect()
con.execute(f"create view lineitem as select * from read_parquet({glob.glob(f'{lake}/lineitem/data/**/*.parquet', recursive=True)})")
CASES = [
    ('l_partkey', 'l_suppkey', ''), ('l_orderkey', 'l_suppkey', ''), ('l_suppkey', 'l_partkey', ''), ('l_shipdate', 'l_orderkey', ''),
    ('l_returnflag', 'l_orderkey', ''), ('l_suppkey', 'l_shipinstruct', ''), ('l_linenumber', 'l_suppkey', ''),
    ('l_partkey', 'l_suppkey', ', sum(l_quantity) s, sum(l_tax) t'), ('l_suppkey', 'l_orderkey', ', sum(l_quantity) s, sum(l_tax) t'),
]


def ours(query, *more):
    times = []
    for _ in range(3):
        p = subprocess.run([binary, *options, *more, '--folder', lake, f'explain analyze {query}'], capture_output=True, text=True)
        if p.returncode: sys.exit(p.stderr[:500])
        times.append(float(re.search(r'rows in ([\d,.]+) ms', p.stdout).group(1).replace(',', '')))
    return f"{statistics.median(times):6.0f} ms {re.search(r'memory: ([0-9,.]+ .B) at most in the process', p.stdout).group(1):>11}"


def theirs(query):
    times = []
    for _ in range(3):
        start = time.perf_counter()
        con.execute(query).fetchall()
        times.append((time.perf_counter() - start) * 1000)
    return f'{statistics.median(times):6.0f} ms'


for k, v, more in CASES:
    totals = ', sum(s), sum(t)' if more else ''
    q = f'select sum(c), max(c), count(*){totals} from (select {k} k, count(distinct {v}) c{more} from lineitem group by 1)'
    print(f"{k + ', ' + v + (' and sums' if more else ''):36} without {ours(q, '--without', 'pairs-first')}   with {ours(q)}   DuckDB {theirs(q)}", flush=True)
