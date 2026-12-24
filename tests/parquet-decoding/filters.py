"""filters.py LINEITEM.parquet BINARY... [-- WORD...]: nanoseconds a row on one worker for filters, sums and a small grouping over TPC-H
lineitem, for one or more builds and Quixote if its package is installed. Best of 5 warm runs with the data cache off. WORDs pick the queries that
contain one. Compares the builds' answers with DuckDB's."""
import os
import re
import subprocess
import sys
import time

import duckdb

args, words = sys.argv[1:], []
if "--" in args:
    args, words = args[:args.index("--")], args[args.index("--") + 1:]
path, builds = args[0], args[1:]
YEAR = "l_receiptdate >= DATE '1994-01-01' AND l_receiptdate < DATE '1995-01-01'"
Q12 = f"l_shipmode IN ('MAIL', 'SHIP') AND {YEAR} AND l_commitdate < l_receiptdate AND l_shipdate < l_commitdate"
QUERIES = [
    "SELECT count(*) FROM T WHERE l_commitdate < l_receiptdate",
    f"SELECT count(*) FROM T WHERE {YEAR}",
    f"SELECT count(*) FROM T WHERE l_shipmode IN ('MAIL', 'SHIP') AND {YEAR}",
    f"SELECT count(*) FROM T WHERE {Q12}",
    f"SELECT count(*), sum(l_orderkey) FROM T WHERE {Q12}",
    "SELECT sum(l_orderkey) FROM T",
    "SELECT sum(l_extendedprice) FROM T",
    "SELECT l_returnflag, l_linestatus, count(*) FROM T GROUP BY 1, 2 ORDER BY 1, 2",
]
try:
    import quixote
    other = quixote.Session(quixote.Runtime(cpu_threads=1))
    other.register("T", path)
except ImportError:
    other = None
rows, bad = duckdb.sql(f"SELECT count(*) FROM '{path}'").fetchall()[0][0], 0
print("| Query | " + " | ".join([os.path.basename(b) for b in builds] + ["Quixote"] * (other is not None)) + " |")
print("|---|" + "---:|" * (len(builds) + (other is not None)))
for q in QUERIES:
    if words and not any(w in q for w in words):
        continue
    sql, cells = re.sub(r"\bT\b", lambda _: f"'{path}'", q), []
    want = [[str(v) for v in row] for row in duckdb.sql(sql).fetchall()]
    for b in builds:
        p = subprocess.run([b, "--no-init", "--cache-memory", "0", "--workers", "1", "--repeat", "5", sql], capture_output=True, text=True)
        times = [int(x) for x in re.findall(r"time_us=(\d+)", p.stdout + p.stderr)]
        lines = [x for x in p.stdout.split("\n") if x and not x.startswith("time_us=")]
        right = bool(times) and [[v.strip('"') for v in x.split(",")] for x in lines[1:]] == want
        bad += not right
        cells.append(f"{min(times) * 1e3 / rows:.1f}" if right else "wrong")
    if other:
        times = []
        for _ in range(5):
            start = time.perf_counter()
            other.execute(q)
            times.append(time.perf_counter() - start)
        cells.append(f"{min(times) * 1e9 / rows:.1f}")
    print(f"| `{q}` | " + " | ".join(cells) + " |", flush=True)
sys.exit(bad > 0)
