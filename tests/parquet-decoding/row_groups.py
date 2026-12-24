"""row_groups.py BINARY S3SIM DIR [LATENCY_US CONN_MBPS TOTAL_MBPS]: the same TPC-H SF4 lineitem, ordered by l_shipdate, with row
groups of four sizes, read cold from the simulated S3 server: median and least time of 3, requests and bytes. Ends with an error
when an answer differs. Needs DuckDB's tpch extension. DIR takes 4 GB."""
import json, os, re, subprocess, sys, time, urllib.request
import duckdb

SIZES = (122880, 262144, 1048576, 4194304)
QUERIES = {
    "Q1-like": "SELECT l_returnflag, l_linestatus, sum(l_quantity), sum(l_extendedprice), sum(l_extendedprice * (1 - l_discount)), count(*) "
               "FROM T WHERE l_shipdate <= DATE '1998-09-02' GROUP BY 1, 2 ORDER BY 1, 2",
    "Q6": "SELECT sum(l_extendedprice * l_discount) FROM T WHERE l_shipdate >= DATE '1994-01-01' AND l_shipdate < DATE '1995-01-01' "
          "AND l_discount BETWEEN 0.05 AND 0.07 AND l_quantity < 24",
    "one column": "SELECT sum(l_partkey) FROM T",
    "one day": "SELECT sum(l_extendedprice), max(l_comment) FROM T WHERE l_shipdate = DATE '1995-03-15'",
    "one order": "SELECT sum(l_extendedprice), count(*) FROM T WHERE l_orderkey = 7000001",
}
binary, sim, folder = (os.path.abspath(x) for x in sys.argv[1:4])
latency, conn, total = sys.argv[4:7] or ("30000", "90", "600")
bucket = folder + "/root/lake"
os.makedirs(bucket, exist_ok=True)
source = folder + "/source.parquet"
if not os.path.exists(source):
    con = duckdb.connect()
    con.execute("INSTALL tpch; LOAD tpch; CALL dbgen(sf = 4)")
    con.execute(f"COPY (FROM lineitem ORDER BY l_shipdate) TO '{source}' (COMPRESSION zstd)")
for n in SIZES:
    if not os.path.exists(f"{bucket}/r{n}.parquet"):
        subprocess.run([binary, "--no-init", f"COPY (SELECT * FROM '{source}' ORDER BY l_shipdate) TO '{bucket}/r{n}.parquet' (ROW_GROUP_SIZE {n})"],
                       check=True, capture_output=True)
AT = "http://127.0.0.1:9110"
web = urllib.request.build_opener(urllib.request.ProxyHandler({}))
env = {"PATH": "/usr/bin", "AWS_ENDPOINT_URL": AT, "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "y", "AWS_REGION": "us-east-1"}
server = subprocess.Popen(["taskset", "-c", "3", sim, "--port", "9110", "--latency-us", latency, "--jitter-us", str(int(latency) // 3),
                           "--conn-mbps", conn, "--total-mbps", total, folder + "/root"])
bad = 0
try:
    time.sleep(1)
    for name, sql in QUERIES.items():
        first = None
        for n in SIZES:
            times = []
            for _ in range(3):
                web.open(urllib.request.Request(AT + "/_sim/reset", method="POST")).read()
                start = time.perf_counter()
                q = re.sub(r"\bT\b", f"'s3://lake/r{n}.parquet'", sql)
                p = subprocess.run(["taskset", "-c", "0-2", binary, "--no-init", q], env=env, capture_output=True, text=True)
                times.append(time.perf_counter() - start)
            answer = (p.returncode, re.sub(r"time_us=\d+", "", p.stdout))
            first = first or answer
            bad += answer != first or p.returncode != 0
            s = json.loads(web.open(AT + "/_sim/stats").read())
            print(f"{name:11}{n:9} rows {sorted(times)[1]:6.2f} s (least {min(times):.2f}) {s['gets']:4} requests {s['bytes'] / 1e6:7.1f} MB"
                  f"  {'same' if answer == first and p.returncode == 0 else 'DIFFERS'}", flush=True)
finally:
    server.terminate()
sys.exit(bad > 0)
