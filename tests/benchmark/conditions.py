#!/usr/bin/env python3
"""Cold-latency comparison of iceblood and DuckDB over Iceberg tables and over their Parquet files.

Usage: conditions.py SUITE LAKE [options]     SUITE is tpch, tpcds or a folder of .sql files, LAKE as in lake/tpch-sf10-plain

`bench run` scans Iceberg tables in both engines. This adds direct Parquet scans, which skip Iceberg metadata resolution (valid
only for tables without deletes), and variants with warm metadata. Each run is a new process.

Latency:
- iceblood: process wall time. "startup ms" is the part outside the statement's time_us: exec, TLS setup, output, exit.
- DuckDB: query execution only, in a running process with open connections. "CREATE VIEW ms" is reported separately; view
  binding over Parquet reads footers.

Warm-metadata variants:
- DuckDB, "metadata cache": enable_http_metadata_cache and parquet_metadata_cache, populated by view binding.
- iceblood, "warm metadata": DESCRIBE of each Iceberg table, or CREATE TEMP VIEW over each file list, in the same process.
  Latency is the query's time_us; "bind ms" is the rest of the process.

Requests are GET + HEAD + LIST. Requests and bytes include view binding and warm-up. Reports the median of the rounds (the lower of
two). Doesn't verify results; `bench run` does.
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

import versions

import duckdb

import tpch

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("suite")
ap.add_argument("lake")
ap.add_argument("--root", required=True, help="the folder that s3sim serves")
ap.add_argument("--ca", required=True)
ap.add_argument("--store", default="localhost:9443")
ap.add_argument("--sim", default="http://localhost:9100")
ap.add_argument("--extensions", default="")
ap.add_argument("--iceblood", default="iceblood")
ap.add_argument("--cpus", default="0-2")
ap.add_argument("--rounds", type=int, default=2)
ap.add_argument("--queries", default="", help="numbers or file names with commas (default all)")
ap.add_argument("--other-duckdb", default="", metavar="NAME=PYTHON=EXTENSIONS", help="another DuckDB version to scan Parquet: an interpreter that has it, and its extension directory")
ap.add_argument("--only", default="", help="variants to run, with semicolons (default all)")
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
loaded = set(sys.modules)
t0 = time.monotonic()
for s in x["views"]: c.execute(s)
t1 = time.monotonic()
c.execute(x["sql"]).fetchall()
t2 = time.monotonic()
if set(sys.modules) - loaded: sys.exit(f"imported inside a timed run: {set(sys.modules) - loaded}")
print(t1 - t0, t2 - t1)
"""


def ask(path, post=False):
    return opener.open(urllib.request.Request(a.sim + "/_sim/" + path, data=b"" if post else None)).read()


if a.suite in ("tpch", "tpcds"):
    con = duckdb.connect()
    if a.extensions:
        con.execute(f"SET extension_directory='{a.extensions}'")
    con.execute(f"LOAD {a.suite}")
    queries = {f"Q{n}": q for n, q in tpch.queries(con, tpch.scale_in(a.lake) if a.suite == "tpch" else 1, a.suite).items()}
    con.close()
else:
    found = [os.path.basename(f)[:-4] for f in glob.glob(os.path.join(a.suite, "*.sql"))]
    queries = {n: open(os.path.join(a.suite, n + ".sql")).read() for n in sorted(found, key=lambda n: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", n)])}
queries = {n: q.strip().rstrip(";") for n, q in queries.items()}
chosen = [n if n in queries else "Q" + n for n in a.queries.split(",")] if a.queries else list(queries)
CACHES = ["SET enable_http_metadata_cache=true", "SET parquet_metadata_cache=true"]
tables = sorted(os.listdir(os.path.join(a.root, a.lake)))
setup = ([f"SET extension_directory='{a.extensions}'"] if a.extensions else []) + [
    "LOAD avro", "LOAD httpfs", "LOAD iceberg", "SET threads=12", "SET enable_server_cert_verification=true", f"SET ca_cert_file='{a.ca}'",
    f"CREATE SECRET s (TYPE s3, KEY_ID 'k', SECRET 's', ENDPOINT '{a.store}', URL_STYLE 'path', REGION 'us-east-1')"]


def tables_of(sql):
    """Tables that the query names. `a.t` is a column."""
    return [t for t in tables if re.search(rf"(?<![.\w]){t}\b(?!\.)", sql, re.I)]


def files(t):
    found = glob.glob(os.path.join(a.root, a.lake, t, "data", "**", "*.parquet"), recursive=True)
    return ["s3://" + os.path.relpath(f, a.root) for f in sorted(found)]


def iceberg(t):
    return f"iceberg_scan('s3://{a.lake}/{t}')"


def parquet(t):
    return f"read_parquet({files(t)!r})"


# Table function and extra settings of each DuckDB variant.
VIEWS = {"DuckDB, Iceberg": (iceberg, []), "DuckDB, Parquet": (parquet, []),
         "DuckDB, Iceberg, metadata cache": (iceberg, CACHES), "DuckDB, Parquet, metadata cache": (parquet, CACHES)}
PYTHON = {}  # Interpreter and extension directory of the variants of another version.
if a.other_duckdb:
    name, *where = a.other_duckdb.split("=")
    for e in ("DuckDB, Parquet", "DuckDB, Parquet, metadata cache"):
        other = e.replace("DuckDB", f"DuckDB {name}")
        VIEWS[other], PYTHON[other] = VIEWS[e], where


def over_files(sql):
    """Binds each table to its Parquet files through a CTE."""
    names = tables_of(sql)
    with_ = ", ".join(f"{t} AS (SELECT * FROM read_parquet({files(t)!r}))" for t in names)
    own = re.match(r"\s*WITH\s+(RECURSIVE\s+)?", sql, re.I)
    if own:
        return f"WITH {own[1] or ''}{with_}, {sql[own.end():]}"
    return f"WITH {with_} {sql}"


def warm_up(engine, sql):
    """Statements that warm the metadata of the query's tables."""
    names = tables_of(sql)
    if engine == "iceblood, Iceberg, warm metadata":
        return "".join(f"DESCRIBE {t};\n" for t in names)
    return "".join(f"CREATE TEMP VIEW {t} AS FROM read_parquet({files(t)!r});\n" for t in names)


def run(engine, sql):
    """Latency in ms, requests, MB, and startup, bind or CREATE VIEW time in ms."""
    ask("reset", True)
    if engine in OURS or engine in WARM:
        if engine in WARM:
            sql = warm_up(engine, sql) + sql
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
            if engine in WARM:
                took = query
    else:
        names = tables_of(sql)
        source, more = VIEWS[engine]
        python, extensions = PYTHON.get(engine, (sys.executable, a.extensions))
        base = setup if engine not in PYTHON else [f"SET extension_directory='{extensions}'"] + [
            q for q in setup if not re.match("LOAD (avro|iceberg)|SET extension_directory", q)]
        x = {"setup": base + more, "views": [f"CREATE VIEW {t} AS FROM {source(t)}" for t in names], "sql": sql}
        r = subprocess.run(["taskset", "-c", a.cpus, python, "-c", DUCK, json.dumps(x)], env=env, capture_output=True, text=True)
        beside, took = map(float, r.stdout.split()[-2:]) if r.returncode == 0 else (0, 0)
    if r.returncode:
        sys.exit(f"{engine}: {r.stderr[-1000:]}")
    s = json.loads(ask("stats"))
    return took * 1000, s["gets"] + s["heads"] + s["lists"], s["bytes"] / 1e6, beside * 1000


def check_paths():
    """Fails if a manifest or data file path points outside the store: engines would read it from local disk, unmetered."""
    c = duckdb.connect()
    for q in setup:
        c.execute(q)
    for t in tables:
        found = c.execute(f"SELECT DISTINCT unnest([manifest_path, file_path]) FROM iceberg_metadata('s3://{a.lake}/{t}')").fetchall()
        outside = [p for (p,) in found if not p.startswith("s3://")]
        if outside or not found:
            sys.exit(f"{a.lake}/{t} has paths outside the store: {outside[:3]}")


check_paths()
ask(f"set?latency-us={a.latency_us}&jitter-us={a.jitter_us}&conn-mbps={a.conn_mbps}&total-mbps={a.total_mbps}&fail-every=0", True)
OURS = ["iceblood, Iceberg", "iceblood, Parquet"]
WARM = ["iceblood, Iceberg, warm metadata", "iceblood, Parquet, warm metadata"]
engines = [e for e in [*OURS, *WARM, *VIEWS] if not a.only or e in a.only.split(";")]
times = {e: {} for e in engines}
beside = {e: {} for e in engines}
WORD = {**{e: "startup" for e in OURS}, **{e: "bind" for e in WARM}, **{e: "CREATE VIEW" for e in VIEWS}}
print(f"{a.lake}, {a.latency_us / 1000:g} to {(a.latency_us + a.jitter_us) / 1000:g} ms, {a.conn_mbps} MB/s a connection, {a.total_mbps} in all\n")
used = {"iceblood": versions.program(a.iceblood), "DuckDB": versions.package(sys.executable, "duckdb")}
if a.other_duckdb:
    used[a.other_duckdb.split("=")[0]] = versions.package(a.other_duckdb.split("=")[1], "duckdb")
print(versions.line(used) + "\n")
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
    print(f"| {n} | " + " | ".join(f"{m[0]:.0f} | {m[1]} | {m[2]:.0f} | {m[3]:.0f}" for m in mid.values()) + " |", flush=True)


def compare(o, mine, e, theirs):
    ratio = {n: theirs[n] / mine[n] for n in chosen}
    lost = ", ".join(f"{n} ({r:.2f})" for n, r in sorted(ratio.items(), key=lambda x: x[1]) if r < 1)
    ours, total = sum(mine.values()) / 1000, sum(theirs.values()) / 1000
    print(f"- {o} against {e}: {statistics.geometric_mean(ratio.values()):.2f}x geomean, {total / ours:.2f}x in total "
          f"({ours:.1f} s against {total:.1f}), slower on {sum(r < 1 for r in ratio.values())}: {lost or 'none'}")


def both(e, sign=1):
    return {n: times[e][n] + sign * beside[e][n] for n in chosen}


print()
for e, (_, caches) in VIEWS.items():
    if e not in engines:
        continue
    for o in [o for o in OURS if o in engines]:
        compare(o, times[o], e, times[e])
        compare(f"{o}, excl. startup", both(o, -1), e, times[e])
    if caches:
        for o in [o for o in OURS if o in engines]:
            compare(o, times[o], f"{e}, incl. CREATE VIEW", both(e))
        for o in [o for o in WARM if o in engines]:
            compare(o, times[o], e, times[e])
            compare(f"{o}, incl. bind", both(o), f"{e}, incl. CREATE VIEW", both(e))
for e in PYTHON:
    first = re.sub(r"^DuckDB [^,]*", "DuckDB", e)
    if e in engines and first in engines:
        compare(e, times[e], first, times[first])
