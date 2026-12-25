#!/usr/bin/env python3
"""Runs TPC-H as several streams at once on iceblood, DuckDB or ClickHouse, over the same Iceberg tables.

Usage: concurrent.py ENGINE STREAMS [options]     ENGINE is iceblood, duckdb or clickhouse

Each stream runs all 22 queries in its own order, one after another, as in TPC-H's throughput test. The
engine is one process (one server, for iceblood and ClickHouse) that starts empty. A second pass over the
same streams then shows it with its caches filled. Prints seconds for each pass, the middle and the
95th-percentile time of a query, what was read from the store, and any answer that differs from DuckDB's
own tables. Every engine gets the same limit on its memory: by default they take 80% or more of the
machine's, which is too much beside the files that pin.py holds.

Needs the Python packages duckdb and pyarrow, a lake from `bench make`, and `s3sim` behind a TLS server
(see README.md here). Set the network with bench's options first: whatever `bench run` set last stays.
"""
import argparse
import datetime
import decimal
import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

import duckdb

import versions

TABLES = ["lineitem", "orders", "customer", "part", "partsupp", "supplier", "nation", "region"]

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("engine", choices=["iceblood", "duckdb", "clickhouse"])
ap.add_argument("streams", type=int)
ap.add_argument("--lake", default="lake/tpch-sf10-plain")
ap.add_argument("--reference", required=True, help="the DuckDB database that `bench make` generated")
ap.add_argument("--store", default="localhost:9443")
ap.add_argument("--ca", required=True)
ap.add_argument("--extensions", default="")
ap.add_argument("--iceblood", default="iceblood")
ap.add_argument("--clickhouse", default="clickhouse")
ap.add_argument("--cpus", default="0-2", help="cores for the engine")
ap.add_argument("--threads", type=int, default=3, help="iceblood's workers for each query, 0 for its default")
ap.add_argument("--other-threads", type=int, default=12)
ap.add_argument("--at-once", type=int, default=0, help="queries iceblood runs at once (default: as many as streams)")
ap.add_argument("--cache-mb", type=int, default=4000)
ap.add_argument("--memory-mb", type=int, default=10000, help="what the engine may use in all, its cache included")
ap.add_argument("--sim", default="http://localhost:9100", help="s3sim itself, to ask what was read")
ap.add_argument("--passes", type=int, default=2)
a = ap.parse_args()


def cores(text):
    out = set()
    for part in text.split(","):
        lo, _, hi = part.partition("-")
        out |= set(range(int(lo), int(hi or lo) + 1))
    return out


def plain(v):
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, bool) or v is None or isinstance(v, (int, float)):
        return v
    if isinstance(v, datetime.datetime):
        v = v.date()
    s = str(v)
    try:
        return float(s)
    except ValueError:
        return s


def same(x, y):
    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
        return abs(x - y) <= 1e-9 * max(abs(x), abs(y), 1) + 1e-6
    return x == y


def differs(want, got):
    if len(want) != len(got):
        return f"{len(got)} rows, not {len(want)}"
    for w, g in zip(want, got):
        if len(w) != len(g) or not all(map(same, w, g)):
            return f"{g} is not {w}"[:160]
    return ""


def load(con):
    if a.extensions:
        con.execute(f"SET extension_directory='{a.extensions}'")
    con.execute("LOAD tpch")


ref = duckdb.connect(a.reference, read_only=True)
load(ref)
queries = dict(ref.execute("SELECT query_nr, query FROM tpch_queries()").fetchall())
queries = {n: q.strip().rstrip(";") for n, q in queries.items()}
answers = {n: [[plain(v) for v in r] for r in ref.execute(q).fetchall()] for n, q in queries.items()}
ref.close()

env = dict(os.environ, AWS_ENDPOINT_URL=f"https://{a.store}", AWS_ACCESS_KEY_ID="k", AWS_SECRET_ACCESS_KEY="s",
           AWS_CA_BUNDLE=a.ca)
for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
    env.pop(name, None)
    os.environ.pop(name, None)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
work = tempfile.TemporaryDirectory()
server = None


def start(args, url):
    global server
    log = open(os.path.join(work.name, "log"), "w")
    server = subprocess.Popen(["taskset", "-c", a.cpus, *args], env=env, stdout=log, stderr=log, start_new_session=True)
    for _ in range(200):
        try:
            opener.open(url, timeout=1).read()
            return
        except urllib.error.HTTPError:
            return
        except OSError:
            if server.poll() is not None:
                break
            time.sleep(0.05)
    sys.exit(open(log.name).read()[-2000:] or "the server did not start")


def post(url, text):
    try:
        return opener.open(urllib.request.Request(url, data=text.encode()), timeout=600)
    except urllib.error.HTTPError as e:
        raise RuntimeError(e.read().decode(errors="replace")[:300]) from None


if a.engine == "iceblood":
    import pyarrow.ipc

    start([a.iceblood, "serve", "--listen", "127.0.0.1:8123", "--folder", f"s3://{a.lake}", *(["--workers", str(a.threads)] if a.threads else []),
           "--queries", str(a.at_once or a.streams), "--cache-memory", str(a.cache_mb),
           "--memory", str((a.memory_mb - a.cache_mb) // (a.at_once or a.streams))], "http://127.0.0.1:8123/")

    def run(sql):
        with pyarrow.ipc.open_stream(post("http://127.0.0.1:8123/v1/query", sql)) as r:
            t = r.read_all()
        return list(zip(*(c.to_pylist() for c in t.columns)))
elif a.engine == "clickhouse":
    config = os.path.join(work.name, "config.xml")
    with open(config, "w") as f:
        f.write(f"""<clickhouse><logger><level>error</level><console>1</console></logger><http_port>8124</http_port>
<listen_host>127.0.0.1</listen_host><path>{work.name}/data/</path><tmp_path>{work.name}/tmp/</tmp_path>
<page_cache_max_size>{a.cache_mb * 1000000}</page_cache_max_size><mark_cache_size>500000000</mark_cache_size>
<max_server_memory_usage>{a.memory_mb * 1000000}</max_server_memory_usage>
<users><default><password></password><networks><ip>127.0.0.1</ip></networks><profile>default</profile><quota>default</quota></default></users>
<profiles><default><max_threads>{a.other_threads}</max_threads><join_use_nulls>1</join_use_nulls>
<use_query_condition_cache>0</use_query_condition_cache><use_page_cache_for_object_storage>1</use_page_cache_for_object_storage></default></profiles>
<quotas><default></default></quotas><openSSL><client><caConfig>{a.ca}</caConfig><loadDefaultCAFile>false</loadDefaultCAFile>
<verificationMode>strict</verificationMode></client></openSSL></clickhouse>""")
    start([a.clickhouse, "server", "--config-file", config], "http://127.0.0.1:8124/ping")
    for t in TABLES:
        post("http://127.0.0.1:8124/", f"CREATE TABLE {t} ENGINE = IcebergS3('https://{a.store}/{a.lake}/{t}/', 'k', 's')").read()

    def run(sql):
        text = post("http://127.0.0.1:8124/", sql + " FORMAT TabSeparated").read().decode()
        return [[None if v == "\\N" else v for v in line.split("\t")] for line in text.splitlines()]
else:
    os.sched_setaffinity(0, cores(a.cpus))
    con = duckdb.connect()
    load(con)
    for s in ["LOAD avro", "LOAD httpfs", "LOAD iceberg", "SET GLOBAL enable_server_cert_verification=true",
              f"SET GLOBAL ca_cert_file='{a.ca}'", f"SET threads={a.other_threads}", f"SET memory_limit='{a.memory_mb}MB'",
              f"CREATE SECRET s (TYPE s3, KEY_ID 'k', SECRET 's', ENDPOINT '{a.store}', URL_STYLE 'path', REGION 'us-east-1')"]:
        con.execute(s)
    for t in TABLES:
        con.execute(f"CREATE VIEW {t} AS FROM iceberg_scan('s3://{a.lake}/{t}')")
    local = threading.local()

    def run(sql):
        if not hasattr(local, "con"):
            local.con = con.cursor()
        return local.con.execute(sql).fetchall()

wrong = {}


def sent():
    with opener.open(a.sim + "/_sim/stats") as r:
        return json.load(r)["bytes"]



def stream(k, times):
    order = list(queries)
    random.Random(k).shuffle(order)
    for n in order:
        t0 = time.monotonic()
        try:
            rows = run(queries[n])
            took = time.monotonic() - t0
            why = differs(answers[n], [[plain(v) for v in r] for r in rows])
        except Exception as e:  # a failed query is a result, and the stream goes on
            took, why = time.monotonic() - t0, f"failed: {e}"[:300]
        times.append(took)
        if why:
            wrong.setdefault(n, why)


print(versions.line({a.engine: duckdb.__version__ if a.engine == "duckdb" else versions.program(getattr(a, a.engine))}) + "\n")
print("| Engine | Streams | Pass | Seconds | Queries an hour | Middle s | 95th percentile s | GB read | Wrong or failed |")
print("|---|---:|---:|---:|---:|---:|---:|---:|---:|", flush=True)
try:
    for p in range(a.passes):
        times = []
        threads = [threading.Thread(target=stream, args=(k, times)) for k in range(a.streams)]
        before = sent()
        t0 = time.monotonic()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        took = time.monotonic() - t0
        times.sort()
        print(f"| {a.engine} | {a.streams} | {p + 1} | {took:.1f} | {len(times) * 3600 / took:.0f} | "
              f"{times[len(times) // 2]:.2f} | {times[int(len(times) * 0.95)]:.2f} | {(sent() - before) / 1e9:.1f} | {len(wrong)} |", flush=True)
    for n, why in sorted(wrong.items()):
        print(f"{a.engine} Q{n}: {why}")
finally:
    if server:
        os.killpg(server.pid, signal.SIGTERM)
        server.wait()
sys.exit(1 if wrong else 0)
