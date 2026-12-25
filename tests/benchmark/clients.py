#!/usr/bin/env python3
"""Runs a mix of queries from many clients at once, on `iceblood serve` or on one DuckDB process with a connection for each client.

Usage: clients.py ENGINE MIX CLIENTS.. [options]     ENGINE is iceblood or duckdb, MIX is events or tpch

`events` repeats the short queries of tests/events on its tables, `tpch` the 22 queries of TPC-H. Each client sends
its next query once it has the answer to the last, in an order of its own. The mix runs once from one client and then
--warm seconds from all, unmeasured. Then every query that succeeds and ends within --seconds counts, whenever it
began. Prints queries a second, the median and 99th percentile of latency in ms, the cores used, the peak of private
and shared memory, and answers that differ from the first one or failed. `--answers FILE` keeps the answers of the
first run of each mix there and compares those of later runs, so that engines can be checked against each other.

Needs duckdb and pyarrow, the tables under one `s3sim` behind TLS (README.md here), and Linux."""
import argparse
import datetime
import decimal
import glob
import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import threading
import time
import http.client

import duckdb
import pyarrow.ipc

HERE = os.path.dirname(os.path.abspath(__file__))
SHORT = ["constants_cte", "correlated_empty", "correlated_few", "one_hour", "small_table"]
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("engine", choices=["iceblood", "duckdb"])
ap.add_argument("mix", choices=["events", "tpch"])
ap.add_argument("clients", type=int, nargs="+")
ap.add_argument("--iceblood", default="iceblood")
ap.add_argument("--options", default="", metavar="OPTIONS", help="more options for `iceblood serve`")
ap.add_argument("--queries", default="", help="names with commas (default all of the mix)")
ap.add_argument("--lake", default="lake/tpch-sf10-plain")
ap.add_argument("--store", default="localhost:9443")
ap.add_argument("--ca", required=True)
ap.add_argument("--extensions", default="")
ap.add_argument("--cpus", default="0-2", help="cores for the engine")
ap.add_argument("--threads", type=int, default=12, help="DuckDB's threads")
ap.add_argument("--cache-mb", type=int, default=3000)
ap.add_argument("--memory-mb", type=int, default=9000, help="what the engine may use in all, its cache included")
ap.add_argument("--warm", type=float, default=5)
ap.add_argument("--seconds", type=float, default=20)
ap.add_argument("--answers", default="")
ap.add_argument("--by-query", action="store_true", help="also print the median of each query")
a = ap.parse_args()
for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
    os.environ.pop(name, None)
os.environ["TZ"] = "UTC"
CATALOG = f"https://{a.store}/shapes/cat"
TICK = os.sysconf("SC_CLK_TCK")


def plain(v):
    if isinstance(v, datetime.datetime):
        return v.astimezone(datetime.timezone.utc).replace(tzinfo=None).isoformat() if v.tzinfo else v.isoformat()
    if isinstance(v, datetime.date):
        return f"{v}T00:00:00"
    if isinstance(v, (decimal.Decimal, float)):
        return float(f"{float(v):.9g}")
    return v


def pids():
    """The processes of the engine."""
    if a.engine == "duckdb":
        return [os.getpid()]
    out = []
    for d in glob.glob("/proc/[0-9]*"):
        try:
            if os.getpgid(int(d[6:])) == server.pid or os.getsid(int(d[6:])) == server.pid:
                out.append(int(d[6:]))
        except OSError:
            pass
    return out


def cpu():
    total = 0
    for p in pids():
        try:
            x = open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split()
            total += int(x[11]) + int(x[12])
        except OSError:
            pass
    return total / TICK


def memory():
    """Private and shared bytes."""
    private = 0
    for p in pids():
        try:
            for line in open(f"/proc/{p}/smaps_rollup"):
                if line.startswith("Pss_Anon:"):
                    private += int(line.split()[1]) * 1024
        except OSError:
            pass
    s = os.statvfs("/dev/shm")
    return private, (s.f_blocks - s.f_bfree) * s.f_frsize


con = duckdb.connect()
if a.extensions:
    con.execute(f"SET extension_directory='{a.extensions}'")
if a.mix == "tpch":
    con.execute("LOAD tpch")
    queries = {f"q{n:02}": q.strip().rstrip(";") for n, q in con.execute("SELECT query_nr, query FROM tpch_queries()").fetchall()}
else:
    queries = {n: open(f"{HERE}/../events/queries/{n}.sql").read().strip().rstrip(";") for n in SHORT}
if a.queries:
    queries = {n: queries[n] for n in a.queries.split(",")}
work = tempfile.TemporaryDirectory()
server = None


def start_iceblood(clients):
    global server
    with open(f"{work.name}/init.sql", "w") as f:
        f.write(f"ATTACH '' AS big (TYPE iceberg, URI '{CATALOG}', AUTHORIZATION_TYPE 'none');\n" if a.mix == "events" else "")
    where = ["--init", f"{work.name}/init.sql"] if a.mix == "events" else ["--folder", f"s3://{a.lake}"]
    options = a.options.split()
    if "--queries" not in options:
        options += ["--queries", str(min(clients, 32))]
    if "--memory" not in options:
        options += ["--memory", str((a.memory_mb - a.cache_mb) // int(options[options.index("--queries") + 1]))]
    env = dict(os.environ, AWS_ENDPOINT_URL=f"https://{a.store}", AWS_ACCESS_KEY_ID="k", AWS_SECRET_ACCESS_KEY="s", AWS_REGION="us-east-1", AWS_CA_BUNDLE=a.ca)
    log = open(f"{work.name}/log", "w")
    server = subprocess.Popen(["taskset", "-c", a.cpus, a.iceblood, "serve", "--listen", "127.0.0.1:8123", *where, "--cache-memory", str(a.cache_mb), *options],
                              env=env, stdout=log, stderr=log, start_new_session=True)
    for _ in range(200):
        try:
            http.client.HTTPConnection("127.0.0.1", 8123, timeout=1).connect()
            return
        except OSError:
            if server.poll() is not None:
                break
            time.sleep(0.05)
    sys.exit(open(f"{work.name}/log").read()[-2000:] or "the server did not start")


def start_duckdb():
    lo, _, hi = a.cpus.partition("-")
    os.sched_setaffinity(0, range(int(lo), int(hi or lo) + 1))
    for s in ["LOAD avro", "LOAD httpfs", "LOAD iceberg", f"SET GLOBAL ca_cert_file='{a.ca}'", f"SET threads={a.threads}", f"SET memory_limit='{a.memory_mb}MB'",
              "SET GLOBAL TimeZone='UTC'", f"CREATE SECRET s (TYPE s3, KEY_ID 'k', SECRET 's', ENDPOINT '{a.store}', URL_STYLE 'path', REGION 'us-east-1')"]:
        con.execute(s)
    if a.mix == "events":
        con.execute(f"ATTACH '' AS big (TYPE iceberg, ENDPOINT '{CATALOG}', AUTHORIZATION_TYPE 'none')")
    else:
        for t in ["lineitem", "orders", "customer", "part", "partsupp", "supplier", "nation", "region"]:
            con.execute(f"CREATE VIEW {t} AS FROM iceberg_scan('s3://{a.lake}/{t}')")


class Client:
    """A connection of its own, kept open."""

    def __init__(self):
        self.link = con.cursor() if a.engine == "duckdb" else http.client.HTTPConnection("127.0.0.1", 8123, timeout=600)

    def ask(self, sql):
        """The answer in Arrow's form."""
        if a.engine == "duckdb":
            return self.link.execute(sql).fetchall()
        self.link.request("POST", "/v1/query", sql.encode())
        r = self.link.getresponse()
        body = r.read()
        if r.status != 200:
            raise RuntimeError(body.decode(errors="replace")[:300])
        return body

    def rows(self, got):
        if a.engine != "duckdb":
            t = pyarrow.ipc.open_stream(got).read_all()
            got = zip(*(c.to_pylist() for c in t.columns))
        return [[plain(v) for v in r] for r in got]


known = json.load(open(a.answers)) if a.answers and os.path.exists(a.answers) else {}
right = {}  # Answers as they came, once one of them was compared.


def check(c, name, got, wrong):
    if right.get(name) == got:
        return
    rows = json.loads(json.dumps(c.rows(got)))
    if rows != known.setdefault(f"{a.mix} {name}", rows):
        wrong.append(f"{name}: another answer: {str(rows)[:150]}")
    else:
        right[name] = got


def client(k, until, begins, times, wrong):
    c, r = Client(), random.Random(k)
    while True:
        order = list(queries)
        r.shuffle(order)
        for name in order:
            t0 = time.monotonic()
            if t0 >= until:
                return
            try:
                got = c.ask(queries[name])
                took = time.monotonic() - t0
                check(c, name, got, wrong)
                if begins <= t0 + took < until:
                    times.append((name, took))
            except Exception as e:  # a failed query is a result, and the client goes on
                wrong.append(f"{name}: {e}")
                c = Client()


print("| Engine | Mix | Clients | Queries/s | p50 ms | p99 ms | Cores | Private GB | Shared GB | Wrong or failed |")
print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|", flush=True)
if a.engine == "duckdb":
    start_duckdb()
bad = False
for n in a.clients:
    if a.engine == "iceblood":
        start_iceblood(n)
    try:
        times, wrong = [], []
        first = Client()
        for name, sql in queries.items():
            check(first, name, first.ask(sql), wrong)
        begins = time.monotonic() + a.warm
        until = begins + a.seconds
        threads = [threading.Thread(target=client, args=(k, until, begins, times, wrong)) for k in range(n)]
        for t in threads:
            t.start()
        time.sleep(max(begins - time.monotonic(), 0))
        used, peak = cpu(), [0, 0]
        while time.monotonic() < until:
            peak = [max(x) for x in zip(peak, memory())]
            time.sleep(max(min(0.5, until - time.monotonic()), 0))
        end = time.monotonic()
        used = cpu() - used
        for t in threads:
            t.join()
        took = sorted(t for _, t in times) or [0]
        print(f"| {a.engine} | {a.mix} | {n} | {len(took) / a.seconds:.1f} | {took[len(took) // 2] * 1000:.0f} | {took[int(len(took) * 0.99)] * 1000:.0f} | "
              f"{used / (end - begins):.2f} | {peak[0] / 1e9:.1f} | {peak[1] / 1e9:.1f} | {len(wrong)} |", flush=True)
        if a.by_query:
            for name in queries:
                xs = sorted(t for q, t in times if q == name)
                if xs:
                    print(f"  {name}: {len(xs)} times, median {xs[len(xs) // 2] * 1000:.0f} ms")
        for w in sorted(set(wrong))[:5]:
            print("  " + w)
        bad = bad or bool(wrong)
    finally:
        if server:
            os.killpg(server.pid, signal.SIGTERM)
            server.wait()
            server = None
if a.answers:
    json.dump(known, open(a.answers, "w"))
sys.exit(1 if bad else 0)
