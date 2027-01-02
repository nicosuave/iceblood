"""duckdb_versions.py SUITE LAKE_DIR NAME=PYTHON..: query latency of several DuckDB versions, each the `duckdb` package of a Python interpreter,
over the Parquet files of a lake on local disk.

Measures execution alone, without httpfs, for prereleases whose extensions aren't installable. SUITE is tpch or tpcds; this script's own
interpreter needs that extension for the query texts. Each version runs the whole suite in one process per round, with views bound before,
and versions alternate. Prints the lower latency of the rounds, peak RSS and whether results match."""
import argparse
import glob
import json
import math
import os
import subprocess
import sys

import duckdb

import tpch
import versions as labels

RUN = """
import duckdb, glob, hashlib, json, os, sys, time
x = json.loads(sys.stdin.read())
c = duckdb.connect()
c.execute(f"SET threads={x['threads']}"); c.execute(f"SET memory_limit='{x['memory']}'"); c.execute("SET parquet_metadata_cache=true"); c.execute("SET enable_progress_bar=false")
for t in sorted(os.listdir(x['lake'])):
    c.execute(f"CREATE VIEW {t} AS FROM read_parquet({sorted(glob.glob(x['lake'] + '/' + t + '/data/**/*.parquet', recursive=True))!r})")
norm = lambda v: f"{v:.6g}" if isinstance(v, float) else str(v)
loaded = set(sys.modules)
for n, q in x['queries']:
    t = time.monotonic()
    try:
        r = c.execute(q).fetchall(); t = time.monotonic() - t
        if set(sys.modules) - loaded: sys.exit(f'imported inside a timed run: {set(sys.modules) - loaded}')
        print(json.dumps([n, t * 1000, hashlib.md5(repr(sorted([norm(v) for v in row] for row in r)).encode()).hexdigest()]), flush=True)
    except duckdb.Error as e:
        print(json.dumps([n, None, str(e)[:200]]), flush=True)
"""

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("suite", choices=["tpch", "tpcds"])
ap.add_argument("lake")
ap.add_argument("versions", nargs="+", metavar="NAME=PYTHON")
ap.add_argument("--extensions", default="")
ap.add_argument("--cpus", default="0-2")
ap.add_argument("--threads", type=int, default=3)
ap.add_argument("--memory", default="9GB")
ap.add_argument("--rounds", type=int, default=2)
ap.add_argument("--queries", default="", help="numbers with commas (default all)")
a = ap.parse_args()

con = duckdb.connect()
if a.extensions:
    con.execute(f"SET extension_directory='{a.extensions}'")
con.execute(f"LOAD {a.suite}")
queries = [(n, q) for n, q in tpch.queries(con, tpch.scale_in(a.lake) if a.suite == "tpch" else 1, a.suite).items() if not a.queries or str(n) in a.queries.split(",")]
versions = dict(x.split("=", 1) for x in a.versions)
given = json.dumps({"threads": a.threads, "memory": a.memory, "lake": os.path.abspath(a.lake), "queries": queries})
got = {v: {} for v in versions}
for k in range(a.rounds):
    for v in list(versions)[::-1 if k % 2 else 1]:
        r = subprocess.run(["taskset", "-c", a.cpus, versions[v], "-c", RUN], input=given, capture_output=True, text=True)
        if r.returncode:
            sys.exit(f"{v}: {r.stderr[-800:]}")
        for n, ms, answer in map(json.loads, r.stdout.splitlines()):
            got[v].setdefault(n, []).append((ms if ms is not None else math.inf, answer))
names = list(versions)
print(labels.line({v: labels.package(versions[v], "duckdb") for v in names}) + "\n")
print("| Query | " + " | ".join(f"{v}, ms" for v in names) + f" | {names[0]} / {names[-1]} |\n|---|" + "---:|" * (len(names) + 1))
ratios = []
for n, _ in queries:
    best = [min(got[v][n]) for v in names]
    ratio = best[0][0] / best[-1][0] if math.isfinite(best[-1][0]) and math.isfinite(best[0][0]) else math.nan
    ratios.append(ratio)
    note = "" if len({x[1] for v in names for x in got[v][n]}) == 1 else " (results differ)"
    print(f"| Q{n} | " + " | ".join(f"{b[0]:,.0f}" for b in best) + f" | {ratio:.2f}x{note} |")
fine = [math.log(x) for x in ratios if x == x]
print(f"\nGeometric mean {math.exp(sum(fine) / len(fine)):.3f}x over {len(fine)} queries")
