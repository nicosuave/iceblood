#!/usr/bin/env python3
"""Compares cold runs of iceblood and DuckDB, each reading the Iceberg tables and reading their Parquet files directly.

Usage: conditions.py SUITE LAKE [options]     SUITE is tpch or tpcds, LAKE as in lake/tpch-sf10-plain

`bench run` has both read Iceberg tables. Given a list of the data files instead, an engine has no Iceberg
metadata to fetch, but someone else must know which files are the table's: that works only for a table
without deletes. This runs all four, at the network that --latency-us and the rest set, to tell what the
metadata costs each engine and how they compare without it.

Each run is a new process. DuckDB's time to create its views is left out, and iceblood's process start is
counted. Creating a view over Parquet files already reads a footer, which DuckDB then needn't read again.
iceblood gets the files in a WITH clause, so it has no such start. Takes the median of the rounds (the lower one of two). Checks no answers: `bench run` does.
"""
import argparse
import glob
import json
import os
import random
import re
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request

import duckdb

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("suite", choices=["tpch", "tpcds"])
ap.add_argument("lake")
ap.add_argument("--root", required=True, help="the folder that s3sim serves")
ap.add_argument("--ca", required=True)
ap.add_argument("--store", default="localhost:9443")
ap.add_argument("--sim", default="http://localhost:9100")
ap.add_argument("--extensions", default="")
ap.add_argument("--iceblood", default="iceblood")
ap.add_argument("--cpus", default="0-2")
ap.add_argument("--rounds", type=int, default=2)
ap.add_argument("--queries", default="", help="numbers with commas (default all)")
ap.add_argument("--latency-us", type=int, default=20000)
ap.add_argument("--jitter-us", type=int, default=0)
ap.add_argument("--conn-mbps", type=int, default=100)
ap.add_argument("--total-mbps", type=int, default=600)
a = ap.parse_args()

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
env = {k: v for k, v in os.environ.items() if k.lower() not in ("https_proxy", "http_proxy")}
env.update(AWS_ENDPOINT_URL=f"https://{a.store}", AWS_ACCESS_KEY_ID="k", AWS_SECRET_ACCESS_KEY="s", AWS_CA_BUNDLE=a.ca)

# Run in a process of its own: argv is the settings as JSON.
DUCK = """
import duckdb, json, sys, time
x = json.loads(sys.argv[1])
c = duckdb.connect()
for s in x["setup"]: c.execute(s)
t0 = time.monotonic()
for s in x["views"]: c.execute(s)
t1 = time.monotonic()
c.execute(x["sql"]).fetchall()
print(t1 - t0, time.monotonic() - t1)
"""


def ask(path, post=False):
    return opener.open(urllib.request.Request(a.sim + "/_sim/" + path, data=b"" if post else None)).read()


con = duckdb.connect()
if a.extensions:
    con.execute(f"SET extension_directory='{a.extensions}'")
con.execute(f"LOAD {a.suite}")
queries = {n: q.strip().rstrip(";") for n, q in con.execute(f"SELECT query_nr, query FROM {a.suite}_queries()").fetchall()}
con.close()
chosen = [int(n) for n in a.queries.split(",")] if a.queries else sorted(queries)
tables = sorted(os.listdir(os.path.join(a.root, a.lake)))
setup = ([f"SET extension_directory='{a.extensions}'"] if a.extensions else []) + [
    "LOAD avro", "LOAD httpfs", "LOAD iceberg", "SET threads=12", "SET enable_server_cert_verification=true", f"SET ca_cert_file='{a.ca}'",
    f"CREATE SECRET s (TYPE s3, KEY_ID 'k', SECRET 's', ENDPOINT '{a.store}', URL_STYLE 'path', REGION 'us-east-1')"]


def files(t):
    found = glob.glob(os.path.join(a.root, a.lake, t, "data", "**", "*.parquet"), recursive=True)
    return ["s3://" + os.path.relpath(f, a.root) for f in sorted(found)]


VIEWS = {"DuckDB, Iceberg": lambda t: f"iceberg_scan('s3://{a.lake}/{t}')", "DuckDB, Parquet": lambda t: f"read_parquet({files(t)!r})"}


def over_files(sql):
    """The query with its tables as the lists of their files."""
    names = [t for t in tables if re.search(rf"\b{t}\b", sql, re.I)]
    with_ = ", ".join(f"{t} AS (SELECT * FROM read_parquet({files(t)!r}))" for t in names)
    own = re.match(r"\s*WITH\s+(RECURSIVE\s+)?", sql, re.I)
    if own:
        return f"WITH {own[1] or ''}{with_}, {sql[own.end():]}"
    return f"WITH {with_} {sql}"


def run(engine, sql):
    ask("reset", True)
    if engine.startswith("iceblood"):
        if engine.endswith("Parquet"):
            sql = over_files(sql)
        with tempfile.NamedTemporaryFile("w", suffix=".sql") as f:
            f.write(sql)
            f.flush()
            t0 = time.monotonic()
            r = subprocess.run(["taskset", "-c", a.cpus, a.iceblood, "--no-init", "--folder", f"s3://{a.lake}", "--workers", "3", "--file", f.name],
                               env=env, capture_output=True, text=True)
            took = time.monotonic() - t0
    else:
        names = [t for t in tables if re.search(rf"\b{t}\b", sql, re.I)]
        x = {"setup": setup, "views": [f"CREATE VIEW {t} AS FROM {VIEWS[engine](t)}" for t in names], "sql": sql}
        r = subprocess.run(["taskset", "-c", a.cpus, sys.executable, "-c", DUCK, json.dumps(x)], env=env, capture_output=True, text=True)
        took = float(r.stdout.split()[-1]) if r.returncode == 0 else 0
    if r.returncode:
        sys.exit(f"{engine}: {r.stderr[-1000:]}")
    s = json.loads(ask("stats"))
    return took * 1000, s["gets"], s["bytes"] / 1e6


ask(f"set?latency-us={a.latency_us}&jitter-us={a.jitter_us}&conn-mbps={a.conn_mbps}&total-mbps={a.total_mbps}&fail-every=0", True)
OURS = ["iceblood, Iceberg", "iceblood, Parquet"]
engines = [*OURS, *VIEWS]
times = {e: {} for e in engines}
print(f"{a.lake}, {a.latency_us / 1000:g} to {(a.latency_us + a.jitter_us) / 1000:g} ms, {a.conn_mbps} MB/s a connection, {a.total_mbps} in all\n")
print("| Query | " + " | ".join(f"{e} ms | requests | MB" for e in engines) + " |\n|---|" + "---:|" * 12)
for n in chosen:
    got = {e: [] for e in engines}
    for _ in range(a.rounds):
        for e in random.sample(engines, len(engines)):
            got[e].append(run(e, queries[n]))
    mid = {e: sorted(v)[(len(v) - 1) // 2] for e, v in got.items()}
    for e in engines:
        times[e][n] = mid[e][0]
    print(f"| Q{n} | " + " | ".join(f"{m[0]:.0f} | {m[1]} | {m[2]:.0f}" for m in mid.values()) + " |", flush=True)
print()
for e in VIEWS:
    for o in OURS:
        ratio = {n: times[e][n] / times[o][n] for n in chosen}
        lost = ", ".join(f"Q{n} ({r:.2f})" for n, r in sorted(ratio.items(), key=lambda x: x[1]) if r < 1)
        mine, theirs = sum(times[o].values()) / 1000, sum(times[e].values()) / 1000
        print(f"- {o} against {e}: {statistics.geometric_mean(ratio.values()):.2f}x typical, {theirs / mine:.2f}x in total "
              f"({mine:.1f} s against {theirs:.1f}), behind on {sum(r < 1 for r in ratio.values())}: {lost or 'none'}")
