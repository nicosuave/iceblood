#!/usr/bin/env python3
"""Reads large results of `SELECT *` over TPC-H's lineitem from `iceblood serve`, a ClickHouse server or DuckDB, as Arrow streams.

Usage: large_results.py ENGINE MILLIONS.. [options]     ENGINE is iceblood, clickhouse or duckdb, MILLIONS the rows of each result

Runs each result twice and prints the second run: the time until the first bytes of a record batch are there and until all are, GB of Arrow a
second, and the peak of the engine's private and shared memory, sampled every 100 ms. `--client-mbps N` has a client that reads no faster than
that, and `--early MB` one that hangs up after so much, for which the last column says how long the engine still used a core. DuckDB has no
server: its result is read in this process, batch by batch.

Needs duckdb and pyarrow, the lake under one `s3sim` behind TLS (README.md here), and Linux."""
import argparse
import glob
import http.client
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

import versions

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("engine", choices=["iceblood", "clickhouse", "duckdb"])
ap.add_argument("millions", type=float, nargs="+")
ap.add_argument("--iceblood", default="iceblood")
ap.add_argument("--clickhouse", default="clickhouse")
ap.add_argument("--options", default="", help="more options for `iceblood serve`")
ap.add_argument("--sql", default="SELECT * FROM lineitem WHERE l_orderkey <= {key}", help="the query, with {rows} for the number of rows and {key} for the l_orderkey with about as many up to it")
ap.add_argument("--lake", default="lake/tpch-sf10-plain")
ap.add_argument("--store", default="localhost:9443")
ap.add_argument("--ca", required=True)
ap.add_argument("--extensions", default="")
ap.add_argument("--cpus", default="0-2", help="cores for the engine")
ap.add_argument("--threads", type=int, default=12, help="DuckDB's and ClickHouse's threads")
ap.add_argument("--cache-mb", type=int, default=3000)
ap.add_argument("--memory-mb", type=int, default=9000, help="what the engine may use in all, its cache included")
ap.add_argument("--client-mbps", type=float, default=0)
ap.add_argument("--early", type=float, default=0, metavar="MB")
ap.add_argument("--runs", type=int, default=2)
a = ap.parse_args()
for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
    os.environ.pop(name, None)
PORT = 8124 if a.engine == "clickhouse" else 8123
TICK = os.sysconf("SC_CLK_TCK")
work = tempfile.TemporaryDirectory()
server = con = None


def pids():
    if a.engine == "duckdb":
        return [os.getpid()]
    out = []
    for d in glob.glob("/proc/[0-9]*"):
        try:
            if os.getsid(int(d[6:])) == server.pid:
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


def start(args, env):
    global server
    log = open(f"{work.name}/log", "w")
    server = subprocess.Popen(["taskset", "-c", a.cpus, *args], env=env, stdout=log, stderr=log, start_new_session=True)
    for _ in range(400):
        try:
            socket.create_connection(("127.0.0.1", PORT), 1).close()
            return
        except OSError:
            if server.poll() is not None:
                break
            time.sleep(0.05)
    sys.exit(open(f"{work.name}/log").read()[-2000:] or "the server did not start")


def post(sql):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=600)
    c.request("POST", "/v1/query" if a.engine == "iceblood" else "/", sql.encode())
    r = c.getresponse()
    if r.status != 200:
        raise RuntimeError(r.read().decode(errors="replace")[:300])
    return c, r


if a.engine == "iceblood":
    env = dict(os.environ, AWS_ENDPOINT_URL=f"https://{a.store}", AWS_ACCESS_KEY_ID="k", AWS_SECRET_ACCESS_KEY="s", AWS_REGION="us-east-1", AWS_CA_BUNDLE=a.ca)
    start([a.iceblood, "serve", "--no-init", "--listen", f"127.0.0.1:{PORT}", "--folder", f"s3://{a.lake}", "--cache-memory", str(a.cache_mb),
           "--total-memory", str(a.memory_mb - a.cache_mb), "--temp", work.name, *a.options.split()], env)
elif a.engine == "clickhouse":
    with open(f"{work.name}/config.xml", "w") as f:
        f.write(f"""<clickhouse><logger><level>error</level><console>1</console></logger><http_port>{PORT}</http_port>
<listen_host>127.0.0.1</listen_host><path>{work.name}/data/</path><tmp_path>{work.name}/tmp/</tmp_path>
<page_cache_max_size>{a.cache_mb * 1000000}</page_cache_max_size><mark_cache_size>500000000</mark_cache_size>
<max_server_memory_usage>{a.memory_mb * 1000000}</max_server_memory_usage>
<users><default><password></password><networks><ip>127.0.0.1</ip></networks><profile>default</profile><quota>default</quota></default></users>
<profiles><default><max_threads>{a.threads}</max_threads><output_format_arrow_compression_method>none</output_format_arrow_compression_method>
<use_query_condition_cache>0</use_query_condition_cache><use_page_cache_for_object_storage>1</use_page_cache_for_object_storage></default></profiles>
<quotas><default></default></quotas><openSSL><client><caConfig>{a.ca}</caConfig><loadDefaultCAFile>false</loadDefaultCAFile>
<verificationMode>strict</verificationMode></client></openSSL></clickhouse>""")
    start([a.clickhouse, "server", "--config-file", f"{work.name}/config.xml"], os.environ)
    post(f"CREATE TABLE lineitem ENGINE = IcebergS3('https://{a.store}/{a.lake}/lineitem/', 'k', 's')")[1].read()
else:
    import duckdb

    lo, _, hi = a.cpus.partition("-")
    os.sched_setaffinity(0, range(int(lo), int(hi or lo) + 1))
    con = duckdb.connect()
    if a.extensions:
        con.execute(f"SET extension_directory='{a.extensions}'")
    for s in ["LOAD avro", "LOAD httpfs", "LOAD iceberg", f"SET GLOBAL ca_cert_file='{a.ca}'", f"SET threads={a.threads}", f"SET memory_limit='{a.memory_mb}MB'",
              f"SET temp_directory='{work.name}'",
              f"CREATE SECRET s (TYPE s3, KEY_ID 'k', SECRET 's', ENDPOINT '{a.store}', URL_STYLE 'path', REGION 'us-east-1')",
              f"CREATE VIEW lineitem AS FROM iceberg_scan('s3://{a.lake}/lineitem')"]:
        con.execute(s)


def chunks(sql):
    """The sizes of what comes, one after the other. The schema counts for little and isn't waited for apart."""
    if a.engine == "duckdb":
        for b in con.sql(sql).to_arrow_reader(100_000):
            yield b.nbytes
        return
    c, r = post(sql + (" FORMAT ArrowStream" if a.engine == "clickhouse" else ""))
    try:
        into = memoryview(bytearray(1 << 20))
        while n := r.readinto(into):
            yield n
    finally:
        # Closes the socket, whatever is left.
        r.close()
        c.close()


def run(sql):
    """Seconds to the first batch and to the end, bytes, and the peaks of memory."""
    peak, over = [0, 0], threading.Event()

    def watch():
        while not over.wait(0.1):
            peak[:] = [max(x) for x in zip(peak, memory())]
    w = threading.Thread(target=watch)
    w.start()
    try:
        t0, first, total = time.monotonic(), None, 0
        for n in chunks(sql):
            total += n
            if first is None and total > 20_000:
                first = time.monotonic() - t0
            if a.client_mbps:
                time.sleep(max(total / a.client_mbps / 1e6 - (time.monotonic() - t0 - (first or 0)), 0))
            if a.early and total > a.early * 1e6:
                break
        return first or 0, time.monotonic() - t0, total, peak
    finally:
        over.set()
        w.join()


print(versions.line({a.engine: duckdb.__version__ if a.engine == "duckdb" else versions.program(getattr(a, a.engine))}) + "\n")
print("| Engine | Million rows | First batch s | All s | GB | GB/s | Private GB | Shared GB | CPU s | Busy after s |")
print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|", flush=True)
try:
    for m in a.millions:
        sql = a.sql.format(rows=int(m * 1e6), key=int(m * 1e6))
        try:
            for _ in range(a.runs):
                used = cpu()
                first, took, total, peak = run(sql)
                after = 0
                if a.early:
                    t0 = time.monotonic()
                    while time.monotonic() - t0 < 60:
                        c0 = cpu()
                        time.sleep(0.2)
                        if cpu() - c0 < 0.05:
                            break
                        after = time.monotonic() - t0
                used = cpu() - used
            print(f"| {a.engine} | {m:g} | {first:.2f} | {took:.1f} | {total / 1e9:.2f} | {total / 1e9 / took:.2f} | {peak[0] / 1e9:.1f} | {peak[1] / 1e9:.1f} | {used:.1f} | {after:.1f} |", flush=True)
        except Exception as e:  # a failed result is one too
            print(f"| {a.engine} | {m:g} | failed: {str(e)[:200]} |", flush=True)
finally:
    if server:
        os.killpg(server.pid, signal.SIGTERM)
        server.wait()
