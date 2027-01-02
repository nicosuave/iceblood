"""Repeated queries at a simulated store: iceblood on the Iceberg tables of a lake, DuckDB on lists of the same files.

    warm.py SUITE LAKE --root DIR --ca FILE --iceblood BIN [--queries 1,2] [--workers 3] [--cores 0-2]

SUITE is tpch, tpcds or a folder of .sql files, LAKE the lake's path in the store, whose files are under DIR. Each query runs four times in one new process of each
engine, with default data caches, and DuckDB with its metadata caches and views made beforehand. Prints the second run, and the best of
the third and fourth. The second still decompresses pages that iceblood then keeps.
"""
import argparse, glob, json, math, os, re, subprocess, sys, tempfile
import duckdb
import tpch

p = argparse.ArgumentParser()
p.add_argument("suite"), p.add_argument("lake")
for name, default in (("root", None), ("ca", None), ("iceblood", "iceblood"), ("store", "localhost:9443"), ("extensions", ""), ("queries", ""), ("workers", "3"), ("cores", "")):
    p.add_argument("--" + name, default=default, required=default is None)
a = p.parse_args()
env = {k: v for k, v in os.environ.items() if k.lower() not in ("https_proxy", "http_proxy")}
env.update(AWS_ENDPOINT_URL=f"https://{a.store}", AWS_ACCESS_KEY_ID="k", AWS_SECRET_ACCESS_KEY="s", AWS_CA_BUNDLE=a.ca, AWS_REGION="us-east-1")
pin = ["taskset", "-c", a.cores] if a.cores else []
DUCK = """
import duckdb, json, sys, time
x = json.load(sys.stdin)
c = duckdb.connect()
for s in x["setup"]: c.execute(s)
for _ in range(4):
    t = time.perf_counter()
    c.execute(x["sql"]).fetchall()
    print((time.perf_counter() - t) * 1000)
"""
found = [f"SET extension_directory='{a.extensions}'"] if a.extensions else []
con = duckdb.connect()
if a.suite in ("tpch", "tpcds"):
    for s in found + [f"LOAD {a.suite}"]: con.execute(s)
    queries = {f"Q{n}": q for n, q in tpch.queries(con, tpch.scale_in(a.lake) if a.suite == "tpch" else 1, a.suite).items()}
else:
    names = [os.path.basename(f)[:-4] for f in glob.glob(f"{a.suite}/*.sql")]
    queries = {n: open(f"{a.suite}/{n}.sql").read() for n in sorted(names, key=lambda n: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", n)])}
queries = {n: q.strip().rstrip(";") + ";" for n, q in queries.items()}
setup = found + ["LOAD httpfs", f"SET threads={a.workers}", "SET enable_progress_bar=false", "SET enable_server_cert_verification=true", f"SET ca_cert_file='{a.ca}'",
                 f"CREATE SECRET s (TYPE s3, KEY_ID 'k', SECRET 's', ENDPOINT '{a.store}', URL_STYLE 'path', REGION 'us-east-1')",
                 "SET enable_http_metadata_cache=true", "SET parquet_metadata_cache=true"]
for t in sorted(os.listdir(f"{a.root}/{a.lake}")):
    files = [f"s3://{a.lake}/{t}/data/{os.path.basename(f)}" for f in sorted(glob.glob(f"{a.root}/{a.lake}/{t}/data/*.parquet"))]
    if files: setup.append(f"CREATE VIEW {t} AS FROM read_parquet({files})")

times = {}
with tempfile.TemporaryDirectory() as d:
    for n in [q if q in queries else "Q" + q for q in a.queries.split(",") if q] or list(queries):
        with open(f"{d}/q.sql", "w") as f: f.write(queries[n])
        o = subprocess.run(pin + [a.iceblood, "--no-init", "--folder", f"s3://{a.lake}", "--workers", a.workers, "--repeat", "4", "--stats", "--file", f"{d}/q.sql"], capture_output=True, text=True, env=env)
        ours = [int(t) / 1000 for t in re.findall(r"time_us=(\d+)", o.stdout + o.stderr)]
        o2 = subprocess.run(pin + [sys.executable, "-c", DUCK], input=json.dumps({"setup": setup, "sql": queries[n]}), capture_output=True, text=True, env=env)
        theirs = [float(t) for t in o2.stdout.split()]
        if len(ours) != 4 or len(theirs) != 4: sys.exit(f"{n} failed: {o.stderr[-300:]} {o2.stderr[-300:]}")
        times[n] = (ours, theirs)
print("| Query | iceblood, second ms | later ms | DuckDB, second ms | later ms |\n|---|---:|---:|---:|---:|")
for n, (x, y) in times.items(): print(f"| {n} | {x[1]:.0f} | {min(x[2:]):.0f} | {y[1]:.0f} | {min(y[2:]):.0f} |")
for name, pick in (("second run", lambda t: t[1]), ("later runs", lambda t: min(t[2:]))):
    r = {n: pick(y) / pick(x) for n, (x, y) in times.items()}
    slow = [f"{n} ({v:.2f})" for n, v in sorted(r.items(), key=lambda i: i[1]) if v < 1]
    print(f"- {name}: {math.exp(sum(map(math.log, r.values())) / len(r)):.2f}x geomean, {sum(pick(x) for x, _ in times.values()) / 1000:.1f} s against {sum(pick(y) for _, y in times.values()) / 1000:.1f}, slower on {len(slow)}: {', '.join(slow) or 'none'}")
