#!/usr/bin/env python3
"""Shows how much memory `iceblood serve` holds after each TPC-H query, to find memory that isn't given back.

Usage: memory.py --reference DB --ca CA [options]

One query at a time, on one engine process. Prints each query's seconds, and the engine's peak and what it
holds afterwards, in MB. With --most, ends with an error if it holds more than that after any query.

Linux only. Needs the Python package duckdb and what concurrent.py needs of a lake and a store.
"""
import argparse
import glob
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

import duckdb

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--reference", required=True, help="the DuckDB database that `bench make` generated")
ap.add_argument("--ca", required=True)
ap.add_argument("--lake", default="lake/tpch-sf10-plain")
ap.add_argument("--store", default="localhost:9443")
ap.add_argument("--extensions", default="")
ap.add_argument("--iceblood", default="iceblood")
ap.add_argument("--cpus", default="0-2")
ap.add_argument("--threads", type=int, default=3)
ap.add_argument("--cache-mb", type=int, default=1000)
ap.add_argument("--memory-mb", type=int, default=1500, help="what a query may gather")
ap.add_argument("--passes", type=int, default=2)
ap.add_argument("--queries", default="", help="numbers with commas (default all)")
ap.add_argument("--most", type=int, default=0)
a = ap.parse_args()

con = duckdb.connect(a.reference, read_only=True)
if a.extensions:
    con.execute(f"SET extension_directory='{a.extensions}'")
con.execute("LOAD tpch")
queries = dict(con.execute("SELECT query_nr, query FROM tpch_queries()").fetchall())
con.close()
chosen = [int(n) for n in a.queries.split(",")] if a.queries else sorted(queries)

env = dict(os.environ, AWS_ENDPOINT_URL=f"https://{a.store}", AWS_ACCESS_KEY_ID="k", AWS_SECRET_ACCESS_KEY="s",
           AWS_CA_BUNDLE=a.ca)
for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
    env.pop(name, None)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
server = subprocess.Popen(["taskset", "-c", a.cpus, a.iceblood, "serve", "--listen", "127.0.0.1:8123", "--warehouse",
                           f"s3://{a.lake}", "--workers", str(a.threads), "--queries", "1", "--cache-memory",
                           str(a.cache_mb), "--memory", str(a.memory_mb)], env=env, start_new_session=True)


def engines():
    """This server's engine processes."""
    out = []
    for d in glob.glob("/proc/[0-9]*"):
        try:
            parent = int(open(d + "/stat").read().rsplit(")", 1)[1].split()[1])
            if parent == server.pid:
                out.append(d)
        except (OSError, IndexError):
            pass
    return out


def held(d, field):
    for line in open(d + "/status"):
        if line.startswith(field + ":"):
            return int(line.split()[1]) // 1000
    return 0


bad = False
try:
    time.sleep(1)
    print("| Pass | Query | Seconds | Peak MB | Then MB |\n|---:|---|---:|---:|---:|")
    for p in range(a.passes):
        for n in chosen:
            for d in engines():
                open(d + "/clear_refs", "w").write("5")  # starts the peak again
            t0 = time.monotonic()
            why = ""
            try:
                opener.open(urllib.request.Request("http://127.0.0.1:8123/v1/query", data=queries[n].encode())).read()
            except urllib.error.HTTPError as e:
                why = " " + e.read().decode(errors="replace")[:200]
            took = time.monotonic() - t0
            now = engines()
            peak, then = sum(held(d, "VmHWM") for d in now), sum(held(d, "VmRSS") for d in now)
            bad |= bool(why) or bool(a.most and then > a.most)
            print(f"| {p + 1} | Q{n} | {took:.2f} | {peak} | {then} |{why}", flush=True)
finally:
    os.killpg(server.pid, signal.SIGTERM)
    server.wait()
sys.exit(1 if bad else 0)
