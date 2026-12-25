#!/usr/bin/env python3
"""Runs a mix of queries from many clients at once, on `iceblood serve`, a ClickHouse server or one DuckDB process with a connection for each client.

Usage: clients.py ENGINE MIX CLIENTS.. [options]     ENGINE is iceblood, duckdb or clickhouse, MIX is events or tpch

`events` repeats the short queries of tests/events on its tables, `tpch` the 22 queries of TPC-H. Each client sends
its next query once it has the answer to the last, in an order of its own. The mix runs once from one client and then
--warm seconds from all, unmeasured. Then every query that succeeds and ends within --seconds counts, whenever it
began. Prints queries a second, the median and 99th percentile of latency in ms, the cores used, the peak of private
and shared memory, and answers that differ from the first one or failed. `--answers FILE` keeps the answers of the
first run of each mix there and compares those of later runs, so that engines can be checked against each other.

`--beside tpch`, `insert` or `merge` keeps --beside-clients others busy all the while: with TPC-H's queries, with INSERTs of
6 million rows of lineitem, or with MERGEs that update 1% of a copy of orders at random places. Two more columns then
have what they got done a minute, where a statement counts for the part of it that was within --seconds, and the median of their
latency in seconds. Writes go to tables in --writes, a REST catalog such as ../writes/rest_catalog.py, or for ClickHouse, which has no
MERGE for Iceberg, to a table in the bucket `writes`.

Needs duckdb and pyarrow, the tables under one `s3sim` behind TLS (README.md here), and Linux."""
import argparse
import datetime
import decimal
import glob
import json
import os
import random
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import http.client
import urllib.error
import urllib.request

import duckdb
import pyarrow.ipc

import versions

HERE = os.path.dirname(os.path.abspath(__file__))
SHORT = ["constants_cte", "correlated_empty", "correlated_few", "one_hour", "small_table"]
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("engine", choices=["iceblood", "duckdb", "clickhouse"])
ap.add_argument("mix", choices=["events", "tpch"])
ap.add_argument("clients", type=int, nargs="+")
ap.add_argument("--iceblood", default="iceblood")
ap.add_argument("--clickhouse", default="clickhouse")
ap.add_argument("--beside", default="", choices=["", "tpch", "insert", "merge"], help="what other clients do meanwhile")
ap.add_argument("--beside-clients", type=int, default=0, help="how many (default 4 for tpch, 1 for writes)")
ap.add_argument("--unique", action="store_true", help="give each query a comment of its own, so that the server knows none of them")
ap.add_argument("--writes", default="http://127.0.0.1:8191", help="the REST catalog to write to")
ap.add_argument("--options", default="", metavar="OPTIONS", help="more options for `iceblood serve`")
ap.add_argument("--queries", default="", help="names with commas (default all of the mix)")
ap.add_argument("--lake", default="lake/tpch-sf10-plain")
ap.add_argument("--store", default="localhost:9443")
ap.add_argument("--ca", required=True)
ap.add_argument("--extensions", default="")
ap.add_argument("--cpus", default="0-2", help="cores for the engine")
ap.add_argument("--threads", type=int, default=12, help="DuckDB's and ClickHouse's threads")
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
PORT = 8124 if a.engine == "clickhouse" else 8123
TPCH = ["lineitem", "orders", "customer", "part", "partsupp", "supplier", "nation", "region"]
USES_TPCH = a.mix == "tpch" or a.beside != ""
WRITES = a.beside in ("insert", "merge")
if a.beside == "merge" and a.engine == "clickhouse":
    ap.error("ClickHouse has no MERGE for Iceberg tables")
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


def number(v):
    """A value of ClickHouse's text form."""
    if v == "\\N":
        return None
    if re.fullmatch(r"\d{4}-\d\d-\d\d", v):
        return f"{v}T00:00:00"
    try:
        return float(f"{float(v):.9g}")
    except ValueError:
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


def clickhouse_sql(sql):
    """TIMESTAMPTZ is DateTime there, which has no fractions and takes no offset, and a name has two parts."""
    sql = re.sub(r"TIMESTAMPTZ '([^'+]*)\+00'", r"toDateTime64('\1', 6, 'UTC')", sql.replace("big.d.", ""))
    return re.sub(r"(\([^()]*\)|[a-z.]+)::VARCHAR::TIMESTAMPTZ", r"toDateTime64(\1::String, 6, 'UTC')", sql)


def mix(name):
    if name == "tpch":
        con.execute("LOAD tpch")
        return {f"q{n:02}": q.strip().rstrip(";") for n, q in con.execute("SELECT query_nr, query FROM tpch_queries()").fetchall()}
    out = {n: open(f"{HERE}/../events/queries/{n}.sql").read().strip().rstrip(";") for n in SHORT}
    return {n: clickhouse_sql(q) for n, q in out.items()} if a.engine == "clickhouse" else out


LINES = "lines" if a.engine == "clickhouse" else "w.d.lines"
SETUP = {"insert": [f"CREATE TABLE {LINES} AS SELECT * FROM lineitem WHERE l_orderkey < 0"], "merge": ["CREATE TABLE w.d.orders AS SELECT * FROM orders"]}
if a.engine == "clickhouse":
    SETUP["insert"] = [f"CREATE TABLE {LINES} AS lineitem ENGINE = IcebergS3('https://{a.store}/writes/lines/', 'k', 's')"]
WRITE = {"insert": f"INSERT INTO {LINES} SELECT * FROM lineitem WHERE l_orderkey <= 6000000",
         "merge": "MERGE INTO w.d.orders t USING (SELECT o_orderkey AS k, o_totalprice + 1 AS p FROM orders WHERE o_custkey % 100 = 7) u ON t.o_orderkey = u.k "
                  "WHEN MATCHED THEN UPDATE SET o_totalprice = u.p"}
queries = mix(a.mix)
others = {} if not a.beside else {a.beside: WRITE[a.beside]} if WRITES else mix("tpch")
if a.queries:
    queries = {n: queries[n] for n in a.queries.split(",")}
work = tempfile.TemporaryDirectory()
server = None


def start(args, env):
    global server
    log = open(f"{work.name}/log", "w")
    server = subprocess.Popen(["taskset", "-c", a.cpus, *args], env=env, stdout=log, stderr=log, start_new_session=True)
    for _ in range(400):
        try:
            http.client.HTTPConnection("127.0.0.1", PORT, timeout=1).connect()
            return
        except OSError:
            if server.poll() is not None:
                break
            time.sleep(0.05)
    sys.exit(open(f"{work.name}/log").read()[-2000:] or "the server did not start")


def start_iceblood():
    with open(f"{work.name}/init.sql", "w") as f:
        f.write(f"ATTACH '' AS big (TYPE iceberg, URI '{CATALOG}', AUTHORIZATION_TYPE 'none');\n" if a.mix == "events" else "")
        f.write(f"ATTACH '' AS w (TYPE iceberg, URI '{a.writes}', AUTHORIZATION_TYPE 'none');\n" if WRITES else "")
    where = ["--init", f"{work.name}/init.sql", *(["--folder", f"s3://{a.lake}"] if USES_TPCH else []), *(["--allow-writes"] if WRITES else [])]
    options = a.options.split()
    if "--memory" not in options and "--total-memory" not in options:
        options += ["--total-memory", str(a.memory_mb - a.cache_mb)]
    env = dict(os.environ, AWS_ENDPOINT_URL=f"https://{a.store}", AWS_ACCESS_KEY_ID="k", AWS_SECRET_ACCESS_KEY="s", AWS_REGION="us-east-1", AWS_CA_BUNDLE=a.ca)
    start([a.iceblood, "serve", "--listen", f"127.0.0.1:{PORT}", *where, "--cache-memory", str(a.cache_mb), *options], env)


def start_clickhouse():
    dirs = tempfile.mkdtemp(dir=work.name)
    with open(f"{dirs}/config.xml", "w") as f:
        f.write(f"""<clickhouse><logger><level>error</level><console>1</console></logger><http_port>{PORT}</http_port>
<listen_host>127.0.0.1</listen_host><path>{dirs}/data/</path><tmp_path>{dirs}/tmp/</tmp_path>
<page_cache_max_size>{a.cache_mb * 1000000}</page_cache_max_size><mark_cache_size>500000000</mark_cache_size>
<max_server_memory_usage>{a.memory_mb * 1000000}</max_server_memory_usage>
<users><default><password></password><networks><ip>127.0.0.1</ip></networks><profile>default</profile><quota>default</quota></default></users>
<profiles><default><max_threads>{a.threads}</max_threads><join_use_nulls>1</join_use_nulls><group_by_use_nulls>1</group_by_use_nulls>
<allow_experimental_insert_into_iceberg>1</allow_experimental_insert_into_iceberg>
<use_query_condition_cache>0</use_query_condition_cache><use_page_cache_for_object_storage>1</use_page_cache_for_object_storage></default></profiles>
<quotas><default></default></quotas><openSSL><client><caConfig>{a.ca}</caConfig><loadDefaultCAFile>false</loadDefaultCAFile>
<verificationMode>strict</verificationMode></client></openSSL></clickhouse>""")
    start([a.clickhouse, "server", "--config-file", f"{dirs}/config.xml"], os.environ)
    c = Client()
    for t in TPCH if USES_TPCH else []:
        c.ask(f"CREATE TABLE {t} ENGINE = IcebergS3('https://{a.store}/{a.lake}/{t}/', 'k', 's')")
    for t in ["events", "payments", "settings", "users", "visits"] if a.mix == "events" else []:
        c.ask(f"CREATE TABLE {t} ENGINE = IcebergS3('https://{a.store}/shapes/{t}/', 'k', 's')")


def start_duckdb():
    lo, _, hi = a.cpus.partition("-")
    os.sched_setaffinity(0, range(int(lo), int(hi or lo) + 1))
    for s in ["LOAD avro", "LOAD httpfs", "LOAD iceberg", f"SET GLOBAL ca_cert_file='{a.ca}'", f"SET threads={a.threads}", f"SET memory_limit='{a.memory_mb}MB'",
              "SET GLOBAL TimeZone='UTC'", f"CREATE SECRET s (TYPE s3, KEY_ID 'k', SECRET 's', ENDPOINT '{a.store}', URL_STYLE 'path', REGION 'us-east-1')"]:
        con.execute(s)
    if a.mix == "events":
        con.execute(f"ATTACH '' AS big (TYPE iceberg, ENDPOINT '{CATALOG}', AUTHORIZATION_TYPE 'none')")
    if WRITES:
        con.execute(f"ATTACH '' AS w (TYPE iceberg, ENDPOINT '{a.writes}', AUTHORIZATION_TYPE 'none')")
    for t in TPCH if USES_TPCH else []:
        con.execute(f"CREATE VIEW {t} AS FROM iceberg_scan('s3://{a.lake}/{t}')")


def create_namespace():
    try:
        urllib.request.urlopen(urllib.request.Request(f"{a.writes}/v1/namespaces", b'{"namespace": ["d"]}', {"Content-Type": "application/json"})).read()
    except urllib.error.HTTPError as e:
        if e.code != 409:
            raise


class Client:
    """A connection of its own, kept open."""

    def __init__(self):
        self.link = con.cursor() if a.engine == "duckdb" else http.client.HTTPConnection("127.0.0.1", PORT, timeout=600)

    def ask(self, sql):
        """The answer as the engine gives it."""
        if a.unique:
            sql += f" /* {''.join(random.choices('abcdefgh', k=16))} */"
        if a.engine == "duckdb":
            return self.link.execute(sql).fetchall()
        self.link.request("POST", "/" if a.engine == "clickhouse" else "/v1/query", sql.encode())
        r = self.link.getresponse()
        body = r.read()
        if r.status != 200:
            raise RuntimeError(body.decode(errors="replace")[:300])
        return body

    def rows(self, got):
        if a.engine == "clickhouse":
            return [[number(v) for v in line.split("\t")] for line in got.decode().splitlines()]
        if a.engine == "iceblood":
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


def other(k, begins, until, done, wrong):
    """Keeps the server busy until `until`. A statement that runs longer is waited for."""
    c, r = Client(), random.Random(1000 + k)
    while True:
        order = list(others)
        r.shuffle(order)
        for name in order:
            t0 = time.monotonic()
            if t0 >= until:
                return
            try:
                c.ask(others[name])
                t1 = time.monotonic()
                done.append((max(min(t1, until) - max(t0, begins), 0) / (t1 - t0), t1 - t0))
            except Exception as e:
                wrong.append(f"beside, {name}: {e}")
                c = Client()
                time.sleep(0.1)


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


print(versions.line({a.engine: duckdb.__version__ if a.engine == "duckdb" else versions.program(getattr(a, a.engine))}) + "\n")
print("| Engine | Mix | Clients | Queries/s | p50 ms | p99 ms | Cores | Private GB | Shared GB | Wrong or failed |" + (" Beside | A minute | p50 s |" if a.beside else ""))
print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|" + ("---|---:|---:|" if a.beside else ""), flush=True)
if WRITES and a.engine != "clickhouse":
    create_namespace()
if a.engine == "duckdb":
    start_duckdb()
bad = False
for n in a.clients:
    if a.engine != "duckdb":
        start_iceblood() if a.engine == "iceblood" else start_clickhouse()
    try:
        times, wrong = [], []
        first = Client()
        for name, sql in queries.items():
            check(first, name, first.ask(sql), wrong)
        for sql in SETUP.get(a.beside, []):
            first.ask(sql)
        begins = time.monotonic() + a.warm
        until = begins + a.seconds
        threads = [threading.Thread(target=client, args=(k, until, begins, times, wrong)) for k in range(n)]
        done, m = [], (a.beside_clients or (1 if WRITES else 4)) if a.beside else 0
        threads += [threading.Thread(target=other, args=(k, begins, until, done, wrong)) for k in range(m)]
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
              f"{used / (end - begins):.2f} | {peak[0] / 1e9:.1f} | {peak[1] / 1e9:.1f} | {len(wrong)} |" + (f" {m} {a.beside} | {sum(x for x, _ in done) * 60 / a.seconds:.1f} | {sorted(t for x, t in done if x > 0)[sum(x > 0 for x, _ in done) // 2]:.1f} |" if any(x > 0 for x, _ in done) else ""), flush=True)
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
