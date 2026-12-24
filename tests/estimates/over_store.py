"""Times of some cases of reads.py over a simulated store, cold, median of 5.

Usage: over_store.py BIN S3SIM DIR    DIR/lake as reads.py makes it. 30 to 40 ms to the first byte, 90 MB/s a connection, 600 MB/s in all
"""
import os, re, statistics, subprocess, sys, time, urllib.request

import reads

CASES = {
    "CTE constant, read once: ts < a + INTERVAL", "CTE constant, read twice: ts < a + INTERVAL", "FULL JOIN, join key on the left",
    "LEFT JOIN, join key on the left", "window, constant partition key", "window, join on partition key", "unused LEFT JOIN on a grouping",
}
PORT = 9110


def grouped(keys):
    return " UNION ALL ".join(f"SELECT {i} AS s, {keys}, sum(v), count(*) FROM events WHERE user_id % 3 = {i} GROUP BY {keys}" for i in range(3))


binary, sim, root = sys.argv[1], sys.argv[2], os.path.abspath(sys.argv[3])
if not os.path.exists(root + "/lake"): reads.make(root + "/lake")
if not os.path.exists(root + "/s3/lake/e"):
    os.makedirs(root + "/s3/lake")
    copy = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../remote/to_store.py")
    subprocess.run([sys.executable, copy, root + "/lake", root + "/s3/lake/e", "s3://lake/e"], check=True, stdout=subprocess.DEVNULL)
env = {**os.environ, "AWS_ENDPOINT_URL": f"http://127.0.0.1:{PORT}", "NO_PROXY": "*", "no_proxy": "*",
       "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "y", "AWS_REGION": "us-east-1"}
store = subprocess.Popen([sim, "--port", str(PORT), root + "/s3"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    time.sleep(1)
    delays = f"http://127.0.0.1:{PORT}/_sim/set?latency-us=30000&jitter-us=10000&conn-mbps=90&total-mbps=600"
    urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(delays, method="POST")).read()
    todo = [(n, s) for n, s in reads.cases() if n in CASES]
    todo.append(("the same without that join", "SELECT count(*), sum(v) FROM events"))
    todo += [(f"three groupings by {k}", grouped(k)) for k in ("event_id", "event_id, cat_id")]
    for name, sql in todo:
        times = []
        for _ in range(5):
            out = subprocess.run([binary, "--no-init", "--folder", "s3://lake/e", "EXPLAIN ANALYZE " + sql], capture_output=True, text=True, env=env)
            if out.returncode: sys.exit(f"{name}: {(out.stderr or out.stdout)[-300:]}")
            n, unit = re.search(r"^[\d,]+ rows in ([\d.,]+) (ms|s)\b", out.stdout, re.M).groups()
            times.append(float(n.replace(",", "")) * (1000 if unit == "s" else 1))
        net = re.search(r"network: ([\d,]+ requests, [\d.,]+ \w+)", out.stdout)[1]
        print(f"{name:46} {statistics.median(times):6.0f} ms  [{min(times):.0f} to {max(times):.0f}]  {net}", flush=True)
finally:
    store.terminate()
