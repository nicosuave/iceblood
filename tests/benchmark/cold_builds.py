#!/usr/bin/env python3
"""Cold-process latency of several iceblood builds, and of DuckDB, on TPC-H or TPC-DS over simulated S3.

Usage: cold_builds.py ROUNDS QUERIES NAME=BINARY... [duck]     QUERIES is all, or numbers with commas

Runs interleave in random order. Every ratio is against the last engine named. Set these:
  ROOT  the folder that s3sim serves          LAKE  such as lake/tpcds-sf1-plain, or tpch-sf10-plain for TPC-H
  CA    the CA of tls.py                      STORE localhost:9443    SIM  http://127.0.0.1:9100
  EXT   DuckDB's extension directory          CPUS  0-2

iceblood's wall time is the whole process; "query" is its own time_us. DuckDB runs on the Parquet files with both metadata caches
on, and only the query counts, in a process whose views have read the footers. Also prints CPU time, requests and MB, and says when
two iceblood runs print different answers (Q39 differs in the last digit of a double, on any build).
"""
import glob
import json
import os
import random
import re
import resource
import statistics
import subprocess
import sys
import time
import urllib.request

import duckdb

import tpch
import versions

ROUNDS, WHICH, SPECS = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
ROOT, LAKE, CA = os.environ["ROOT"], os.environ["LAKE"], os.environ["CA"]
STORE, SIM = os.environ.get("STORE", "localhost:9443"), os.environ.get("SIM", "http://127.0.0.1:9100")
EXT, CPUS = os.environ.get("EXT", ""), os.environ.get("CPUS", "0-2")
ENV = {"PATH": "/usr/bin:/bin", "AWS_ENDPOINT_URL": f"https://{STORE}", "AWS_CA_BUNDLE": CA, "AWS_ACCESS_KEY_ID": "k",
       "AWS_SECRET_ACCESS_KEY": "s", "AWS_REGION": "us-east-1"}
DUCK = """
import duckdb, json, sys, time
x = json.loads(sys.argv[1])
c = duckdb.connect()
for s in x["setup"]: c.execute(s)
loaded = set(sys.modules)
t = time.monotonic()
c.execute(x["sql"]).fetchall()
t = time.monotonic() - t
if set(sys.modules) - loaded: sys.exit(f"imported inside a timed run: {set(sys.modules) - loaded}")
print(t)
"""
SETUP = ([f"SET extension_directory='{EXT}'"] if EXT else []) + [
    "LOAD httpfs", "SET threads=12", "SET parquet_metadata_cache=true", "SET enable_http_metadata_cache=true", "SET enable_server_cert_verification=true",
    f"SET ca_cert_file='{CA}'", f"CREATE SECRET s (TYPE s3, KEY_ID 'k', SECRET 's', ENDPOINT '{STORE}', URL_STYLE 'path', REGION 'us-east-1')"]
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
answers = {}


def sim(path, post=False):
    return opener.open(urllib.request.Request(f"{SIM}/_sim/{path}", data=b"" if post else None)).read()


def cpu():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


def views(sql):
    out = []
    for t in sorted(os.listdir(os.path.join(ROOT, LAKE))):
        if re.search(rf"\b{t}\b", sql, re.I):
            files = ["s3://" + os.path.relpath(f, ROOT) for f in sorted(glob.glob(os.path.join(ROOT, LAKE, t, "data", "**", "*.parquet"), recursive=True))]
            out.append(f"CREATE VIEW {t} AS FROM read_parquet({files!r})")
    return out


def run(binary, n, sql):
    """Wall, query and CPU ms, requests, MB."""
    sim("reset", True)
    spent = cpu()
    if binary == "duck":
        r = subprocess.run(["taskset", "-c", CPUS, sys.executable, "-c", DUCK, json.dumps({"setup": SETUP + views(sql), "sql": sql})], capture_output=True, text=True)
        if r.returncode:
            sys.exit(f"duck, Q{n}: {r.stderr[-800:]}")
        wall = query = float(r.stdout.split()[-1])
    else:
        t = time.monotonic()
        r = subprocess.run(["taskset", "-c", CPUS, binary, "--no-init", "--folder", f"s3://{LAKE}", sql], env=ENV, capture_output=True, text=True)
        wall = time.monotonic() - t
        if r.returncode:
            sys.exit(f"{binary}, Q{n}: {r.stderr[-800:]}")
        query = int(re.findall(r"^time_us=(\d+)$", r.stdout + r.stderr, re.M)[-1]) / 1e6
        rows = "\n".join(x for x in r.stdout.split("\n") if not x.startswith("time_us"))
        if answers.setdefault(n, rows) != rows:
            print(f"Q{n}: answers differ")
    s = json.loads(sim("stats"))
    return wall * 1e3, query * 1e3, (cpu() - spent) * 1e3, s["gets"] + s["heads"] + s["lists"], s["bytes"] / 1e6


con = duckdb.connect()
if EXT:
    con.execute(f"SET extension_directory='{EXT}'")
suite = "tpch" if "tpch" in LAKE else "tpcds"
con.execute(f"LOAD {suite}")
queries = {n: q.strip().rstrip(";") for n, q in tpch.queries(con, tpch.scale_in(LAKE) if suite == "tpch" else 1, suite).items()}
chosen = sorted(queries) if WHICH == "all" else [int(n) for n in WHICH.split(",")]
engines = {("duck" if s == "duck" else s.split("=")[0]): ("duck" if s == "duck" else os.path.realpath(s.split("=", 1)[1])) for s in SPECS}
mid = {e: {} for e in engines}
print(versions.line({e: duckdb.__version__ if path == "duck" else versions.program(path) for e, path in engines.items()}) + "\n")
print("| Query | " + " | ".join(f"{e} ms | query ms | CPU ms | requests | MB" for e in engines) + " |\n|---|" + "---:|" * (5 * len(engines)))
for n in chosen:
    got = {e: [] for e in engines}
    for _ in range(ROUNDS):
        for e in random.sample(list(engines), len(engines)):
            got[e].append(run(engines[e], n, queries[n]))
    for e in engines:
        mid[e][n] = [statistics.median(x[i] for x in got[e]) for i in range(5)]
    print(f"| Q{n} | " + " | ".join("{:.0f} | {:.0f} | {:.0f} | {:.0f} | {:.1f}".format(*mid[e][n]) for e in engines) + " |", flush=True)
print("| all | " + " | ".join(" | ".join(f"{sum(m[i] for m in mid[e].values()):.0f}" for i in range(5)) for e in engines) + " |\n")
last = list(engines)[-1]
for e in list(engines)[:-1]:
    wall = [mid[last][n][0] / mid[e][n][0] for n in chosen]
    query = [mid[last][n][1] / mid[e][n][1] for n in chosen]
    print(f"- {e} against {last}: {statistics.geometric_mean(wall):.3f}x geomean, slower on {sum(x < 1 for x in wall)}; by query time {statistics.geometric_mean(query):.3f}x")
