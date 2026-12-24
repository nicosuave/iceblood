#!/usr/bin/env python3
"""Compares cold runs of iceblood and DuckDB, each reading the Iceberg tables and reading their Parquet files directly.

Usage: conditions.py SUITE LAKE [options]     SUITE is tpch or tpcds, LAKE as in lake/tpch-sf10-plain

`bench run` has both read Iceberg tables. Given a list of the data files instead, an engine has no Iceberg
metadata to fetch, but someone else must know which files are the table's: that works only for a table
without deletes. This runs all four, and each again with the metadata at hand, at the network that --latency-us and the rest set, to tell what the
metadata costs each engine and how they compare without it.

Each run is a new process, and what is timed differs:

- DuckDB's time is the query alone. Its process has started and its views exist, over connections that the query may
  use again. Creating them has a column of its own, "views ms". Over Parquet files it already reads footers.
- iceblood's time is the whole process, so its start and exit count against it. "start ms" says how much of the time that is
  (all but the statement's own time_us), and a summary line leaves it out.

Two more pairs of conditions have the tables' metadata before the clock starts:

- DuckDB, "caches on": with enable_http_metadata_cache and parquet_metadata_cache, the query doesn't fetch again
  what creating the views fetched.
- iceblood, "opened": the same process first runs DESCRIBE on each Iceberg table, or creates a view over each table's files.
  Its time is then the query alone, as DuckDB's is, and "opening ms" is the rest of the process.

Summary lines count these two as well.

Requests are GET, HEAD and LIST, and with the bytes they include what views and opening fetched. Takes the median of the rounds (the lower one of two). Checks no answers: `bench run` does.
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
CACHES = ["SET enable_http_metadata_cache=true", "SET parquet_metadata_cache=true"]
tables = sorted(os.listdir(os.path.join(a.root, a.lake)))
setup = ([f"SET extension_directory='{a.extensions}'"] if a.extensions else []) + [
    "LOAD avro", "LOAD httpfs", "LOAD iceberg", "SET threads=12", "SET enable_server_cert_verification=true", f"SET ca_cert_file='{a.ca}'",
    f"CREATE SECRET s (TYPE s3, KEY_ID 'k', SECRET 's', ENDPOINT '{a.store}', URL_STYLE 'path', REGION 'us-east-1')"]


def files(t):
    found = glob.glob(os.path.join(a.root, a.lake, t, "data", "**", "*.parquet"), recursive=True)
    return ["s3://" + os.path.relpath(f, a.root) for f in sorted(found)]


def iceberg(t):
    return f"iceberg_scan('s3://{a.lake}/{t}')"


def parquet(t):
    return f"read_parquet({files(t)!r})"


# How each of DuckDB's conditions reads a table, and its settings beyond the usual ones.
VIEWS = {"DuckDB, Iceberg": (iceberg, []), "DuckDB, Parquet": (parquet, []),
         "DuckDB, Iceberg, caches on": (iceberg, CACHES), "DuckDB, Parquet, caches on": (parquet, CACHES)}


def over_files(sql):
    """The query with its tables as the lists of their files."""
    names = [t for t in tables if re.search(rf"\b{t}\b", sql, re.I)]
    with_ = ", ".join(f"{t} AS (SELECT * FROM read_parquet({files(t)!r}))" for t in names)
    own = re.match(r"\s*WITH\s+(RECURSIVE\s+)?", sql, re.I)
    if own:
        return f"WITH {own[1] or ''}{with_}, {sql[own.end():]}"
    return f"WITH {with_} {sql}"


def opening(engine, sql):
    """What an iceblood that has its tables open runs before the query."""
    names = [t for t in tables if re.search(rf"\b{t}\b", sql, re.I)]
    if engine == "iceblood, Iceberg, opened":
        return "".join(f"DESCRIBE {t};\n" for t in names)
    return "".join(f"CREATE TEMP VIEW {t} AS FROM read_parquet({files(t)!r});\n" for t in names)


def run(engine, sql):
    """The time in ms, the requests, the MB, and the time in ms of what comes beside the query (see above)."""
    ask("reset", True)
    if engine in OURS or engine in OPENED:
        if engine in OPENED:
            sql = opening(engine, sql) + sql
        elif engine == "iceblood, Parquet":
            sql = over_files(sql)
        with tempfile.NamedTemporaryFile("w", suffix=".sql") as f:
            f.write(sql)
            f.flush()
            t0 = time.monotonic()
            r = subprocess.run(["taskset", "-c", a.cpus, a.iceblood, "--no-init", "--folder", f"s3://{a.lake}", "--workers", "3", "--file", f.name],
                               env=env, capture_output=True, text=True)
            took = time.monotonic() - t0
        if r.returncode == 0:
            query = int(re.findall(r"^time_us=(\d+)$", r.stderr, re.M)[-1]) / 1e6
            beside = took - query
            if engine in OPENED:
                took = query
    else:
        names = [t for t in tables if re.search(rf"\b{t}\b", sql, re.I)]
        source, more = VIEWS[engine]
        x = {"setup": setup + more, "views": [f"CREATE VIEW {t} AS FROM {source(t)}" for t in names], "sql": sql}
        r = subprocess.run(["taskset", "-c", a.cpus, sys.executable, "-c", DUCK, json.dumps(x)], env=env, capture_output=True, text=True)
        beside, took = map(float, r.stdout.split()[-2:]) if r.returncode == 0 else (0, 0)
    if r.returncode:
        sys.exit(f"{engine}: {r.stderr[-1000:]}")
    s = json.loads(ask("stats"))
    return took * 1000, s["gets"] + s["heads"] + s["lists"], s["bytes"] / 1e6, beside * 1000


ask(f"set?latency-us={a.latency_us}&jitter-us={a.jitter_us}&conn-mbps={a.conn_mbps}&total-mbps={a.total_mbps}&fail-every=0", True)
OURS = ["iceblood, Iceberg", "iceblood, Parquet"]
OPENED = ["iceblood, Iceberg, opened", "iceblood, Parquet, opened"]
engines = [*OURS, *OPENED, *VIEWS]
times = {e: {} for e in engines}
beside = {e: {} for e in engines}
WORD = {**{e: "start" for e in OURS}, **{e: "opening" for e in OPENED}, **{e: "views" for e in VIEWS}}
print(f"{a.lake}, {a.latency_us / 1000:g} to {(a.latency_us + a.jitter_us) / 1000:g} ms, {a.conn_mbps} MB/s a connection, {a.total_mbps} in all\n")
print("| Query | " + " | ".join(f"{e} ms | requests | MB | {WORD[e]} ms" for e in engines) + " |\n|---|" + "---:|" * (4 * len(engines)))
for n in chosen:
    got = {e: [] for e in engines}
    for _ in range(a.rounds):
        for e in random.sample(engines, len(engines)):
            got[e].append(run(e, queries[n]))
    mid = {e: sorted(v)[(len(v) - 1) // 2] for e, v in got.items()}
    for e in engines:
        times[e][n] = mid[e][0]
        beside[e][n] = mid[e][3]
    print(f"| Q{n} | " + " | ".join(f"{m[0]:.0f} | {m[1]} | {m[2]:.0f} | {m[3]:.0f}" for m in mid.values()) + " |", flush=True)


def compare(o, mine, e, theirs):
    ratio = {n: theirs[n] / mine[n] for n in chosen}
    lost = ", ".join(f"Q{n} ({r:.2f})" for n, r in sorted(ratio.items(), key=lambda x: x[1]) if r < 1)
    ours, total = sum(mine.values()) / 1000, sum(theirs.values()) / 1000
    print(f"- {o} against {e}: {statistics.geometric_mean(ratio.values()):.2f}x typical, {total / ours:.2f}x in total "
          f"({ours:.1f} s against {total:.1f}), behind on {sum(r < 1 for r in ratio.values())}: {lost or 'none'}")


def both(e, sign=1):
    return {n: times[e][n] + sign * beside[e][n] for n in chosen}


print()
for e, (_, caches) in VIEWS.items():
    for o in OURS:
        compare(o, times[o], e, times[e])
        compare(f"{o} without its start", both(o, -1), e, times[e])
    if caches:
        for o in OURS:
            compare(o, times[o], f"{e} with its views counted", both(e))
        for o in OPENED:
            compare(o, times[o], e, times[e])
            compare(f"{o} with opening counted", both(o), f"{e} with its views counted", both(e))
