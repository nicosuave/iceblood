"""run.py NAME=ICEBLOOD.. [options]: runs queries/*.sql cold on the tables of make.py, in iceblood builds and in DuckDB, over s3sim behind TLS.

Prints latency, CPU time, peak RSS, requests and MB (medians) as Markdown, and fails if results differ. With two or more builds, the last is
compared with the first, and latency, CPU or RSS above --limit times the first's is reported as a regression, with exit code 1.

Every run is a new process that attaches the catalog and runs one query, in random order. iceblood's latency and CPU time are the whole
process's; DuckDB's are those of ATTACH and the query, without process startup and extension loading."""
import argparse
import csv
import glob
import io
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

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, f"{HERE}/../benchmark")
import versions  # noqa: E402
SETUPS = {"near": ("1-2 ms TTFB, 1250 MB/s", "latency-us=1000&jitter-us=1000&conn-mbps=0&total-mbps=1250"),
          "far": ("40 ms TTFB, 88 MB/s", "latency-us=40000&jitter-us=0&conn-mbps=88&total-mbps=88")}
WIDE = {"distinct_wide": 64}  # Also run with this many threads.

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("builds", nargs="+", metavar="NAME=ICEBLOOD")
ap.add_argument("--ca", required=True)
ap.add_argument("--store", default="localhost:9443")
ap.add_argument("--sim", default="http://localhost:9100")
ap.add_argument("--duckdb", default="duckdb", help="the native command line program, or '' to leave DuckDB out")
ap.add_argument("--extensions", default="")
ap.add_argument("--cpus", default="0-2")
ap.add_argument("--workers", type=int, default=3)
ap.add_argument("--duckdb-threads", type=int, default=12)
ap.add_argument("--rounds", type=int, default=3)
ap.add_argument("--setups", default="near,far")
ap.add_argument("--queries", default="", help="names with commas (default all)")
ap.add_argument("--limit", type=float, default=1.15)
a = ap.parse_args()

builds = dict(x.split("=", 1) for x in a.builds)
engines = list(builds) + (["DuckDB"] if a.duckdb else [])
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
home = tempfile.mkdtemp(prefix="iceblood-events-")
env = {"PATH": "/usr/bin:/bin", "HOME": home, "TZ": "UTC", "AWS_ENDPOINT_URL": f"https://{a.store}", "AWS_ACCESS_KEY_ID": "k", "AWS_SECRET_ACCESS_KEY": "s", "AWS_REGION": "us-east-1", "AWS_CA_BUNDLE": a.ca}
catalog = f"https://{a.store}/shapes/cat"
with open(f"{home}/init.sql", "w") as f:
    f.write(f"ATTACH '' AS big (TYPE iceberg, URI '{catalog}', AUTHORIZATION_TYPE 'none');\n")


def ask(path, post=False):
    return opener.open(urllib.request.Request(f"{a.sim}/_sim/{path}", data=b"" if post else None)).read()


def cells(out):
    """Rows without the header, numbers and timestamps in one form."""
    def one(x):
        x = "" if x == "NULL" else re.sub(r"(\+00(:00)?|Z)$", "", x).replace("T", " ") if re.match(r"\d{4}-\d\d-\d\d", x) else x
        return re.sub(r"\.0+$", "", x)
    return [[one(x) for x in row] for row in csv.reader(io.StringIO(out))][1:]


def run(engine, sql, threads):
    """Seconds, CPU seconds, peak RSS in MB, requests, MB, and the result."""
    ask("reset", True)
    if engine == "DuckDB":
        setup = ([f"SET extension_directory='{a.extensions}'"] if a.extensions else []) + [
            "LOAD httpfs", "LOAD avro", "LOAD iceberg", f"SET threads={threads or a.duckdb_threads}", "SET TimeZone='UTC'", f"SET ca_cert_file='{a.ca}'",
            f"CREATE SECRET (TYPE s3, KEY_ID 'k', SECRET 's', REGION 'us-east-1', ENDPOINT '{a.store}', URL_STYLE 'path')"]
        script = ".output /dev/null\n" + ";\n".join(setup) + f";\n.timer on\nATTACH '' AS big (TYPE iceberg, ENDPOINT '{catalog}', AUTHORIZATION_TYPE 'none');\n.output\n{sql}\n"
        command = [a.duckdb, "-csv", "-header"]
    else:
        with open(f"{home}/query.sql", "w") as f:
            f.write(sql)
        script, command = "", [builds[engine], "--init", f"{home}/init.sql", "--workers", str(threads or a.workers), "--file", f"{home}/query.sql"]
    with tempfile.TemporaryFile("w+") as given, tempfile.TemporaryFile("w+") as out, tempfile.TemporaryFile("w+") as err:
        given.write(script)
        given.seek(0)
        start = time.monotonic()
        p = subprocess.Popen(["taskset", "-c", a.cpus, *command], env=env, stdin=given, stdout=out, stderr=err)
        _, status, used = os.wait4(p.pid, 0)
        took, p.returncode = time.monotonic() - start, status
        out.seek(0)
        err.seek(0)
        text, errors = out.read(), err.read()
    if status or "Error" in errors:
        sys.exit(f"{engine}: {errors[-1000:]}\n{sql}")
    cpu = used.ru_utime + used.ru_stime
    if engine == "DuckDB":
        timer = r"Run Time \(s\): real ([\d.]+) user ([\d.]+) sys ([\d.]+)\n?"
        parts = [tuple(map(float, x)) for x in re.findall(timer, text + errors)]
        if len(parts) != 2:
            sys.exit(f"DuckDB: {len(parts)} timed statements\n{text[-500:]}")
        text = re.sub(timer, "", text)
        took, cpu = sum(x[0] for x in parts), sum(x[1] + x[2] for x in parts)
    s = json.loads(ask("stats"))
    return took, cpu, used.ru_maxrss / 1000, s["gets"] + s["heads"] + s["lists"], s["bytes"] / 1e6, cells(text)


queries = {os.path.basename(p)[:-4]: open(p).read().strip() for p in sorted(glob.glob(f"{HERE}/queries/*.sql"))}
chosen = a.queries.split(",") if a.queries else list(queries)
print(versions.line({n: versions.program(p) for n, p in builds.items()} | ({"DuckDB": versions.program(a.duckdb)} if a.duckdb else {})))
bad = []
for setup in a.setups.split(","):
    ask(f"set?{SETUPS[setup][1]}", True)
    print(f"\n## {setup}: {SETUPS[setup][0]}\n\n| Query | Engine | Latency, ms | CPU, ms | Peak RSS, MB | Requests | MB |\n|---|---|---:|---:|---:|---:|---:|", flush=True)
    for name in chosen:
        for threads in [None] + ([WIDE[name]] if name in WIDE else []):
            label = name + (f", {threads} threads" if threads else "")
            runs = {e: [] for e in engines}
            for _ in range(a.rounds):
                for e in random.sample(engines, len(engines)):
                    runs[e].append(run(e, queries[name], threads))
            results = {e: r[5] for e, x in runs.items() for r in x}
            if any(r[5] != results[engines[0]] for x in runs.values() for r in x):
                bad.append(f"{label}: results differ: " + ", ".join(f"{e} {r[:3]}" for e, r in results.items()))
            middle = {e: [statistics.median(r[i] for r in x) for i in range(5)] for e, x in runs.items()}
            for e, (took, cpu, rss, requests, mb) in middle.items():
                print(f"| {label} | {e} | {took * 1000:,.0f} | {cpu * 1000:,.0f} | {rss:,.0f} | {requests:,.0f} | {mb:,.1f} |", flush=True)
            if len(builds) > 1:
                old, new = (middle[list(builds)[i]] for i in (0, -1))
                for i, what in enumerate(("latency", "CPU", "RSS")):
                    if new[i] > old[i] * a.limit:
                        bad.append(f"{setup}, {label}: {what} {new[i] / old[i]:.2f}x")
print("\n" + "\n".join(f"- {x}" for x in bad) if bad else "")
sys.exit(1 if bad else 0)
