#!/usr/bin/env python3
"""Cold queries that reach one `iceblood serve` together: how much of what they read is fetched more than once, and how long each takes.

    overlap.py S3SIM ROOT FOLDER NAME=ICEBLOOD.. [--net KNOBS] [--rounds 3] [--only same,shifted]

FOLDER is s3://BUCKET with TPC-H's lineitem, orders, partsupp, customer and part, and ROOT the directory with that bucket, which S3SIM serves on core 3.
Servers run on cores 0 to 2, a new one for each run, so that nothing is cached, and builds take turns. The cases:

    alone       one query
    same        eight clients send that query at once
    shifted     eight queries of lineitem at once, whose columns and rows overlap
    staggered   the same, each 60 ms after the one before
    unrelated   five queries at once, each of a table of its own

Prints the median and the longest latency (best round of --rounds by total time, and the median round), GB fetched, that as a multiple of what the case's
queries fetch one after the other on one server, requests, and the most open at once. Fails if an answer differs from that of a query alone. Linux."""
import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("s3sim")
ap.add_argument("root")
ap.add_argument("folder")
ap.add_argument("builds", nargs="+")
ap.add_argument("--net", default="latency-us=30000&jitter-us=10000&conn-mbps=90&total-mbps=600")
ap.add_argument("--rounds", type=int, default=3)
ap.add_argument("--only", default="alone,same,shifted,staggered,unrelated")
ap.add_argument("--options", default="", help="more options for `iceblood serve`")
a = ap.parse_args()
for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"): os.environ.pop(name, None)
STORE, PORT = 9120, 9121
SUMS = "select sum(l_extendedprice * (1 - l_discount)) as r, sum(l_quantity) as q, count(*) as n from lineitem where l_shipdate < date '1998-09-02'"
SHIFTED = [SUMS,
           "select l_returnflag, l_linestatus, sum(l_quantity) as q, sum(l_extendedprice) as p, avg(l_discount) as d from lineitem group by all order by all",
           "select sum(l_extendedprice * l_discount) as r from lineitem where l_shipdate >= date '1994-01-01' and l_shipdate < date '1996-01-01' and l_quantity < 24",
           "select l_shipmode, count(*) as n, sum(l_extendedprice) as p from lineitem group by all order by all",
           "select max(l_extendedprice) as m, min(l_shipdate) as s, max(l_receiptdate) as r from lineitem",
           "select l_suppkey, sum(l_extendedprice * (1 - l_discount)) as r from lineitem where l_shipdate >= date '1996-01-01' group by all order by r desc, l_suppkey limit 5",
           "select count(*) as n from lineitem where l_commitdate < l_receiptdate and l_shipdate < l_commitdate",
           "select l_shipmode, sum(l_quantity) as q from lineitem where l_receiptdate >= date '1995-01-01' group by all order by all"]
UNRELATED = [SUMS, "select o_orderpriority, count(*) as n, sum(o_totalprice) as p, max(o_custkey) as c from orders group by all order by all",
             "select sum(ps_supplycost * ps_availqty) as v, count(distinct ps_suppkey) as s from partsupp", "select c_mktsegment, sum(c_acctbal) as b, max(c_name) as m from customer group by all order by all",
             "select p_brand, avg(p_retailprice) as r, max(p_name) as m from part group by all order by all"]
CASES = {"alone": ([SUMS], 0), "same": ([SUMS] * 8, 0), "shifted": (SHIFTED, 0), "staggered": (SHIFTED, .06), "unrelated": (UNRELATED, 0)}


def http(url, data=None):
    with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=120) as r: return r.read()


def sim(what, post=False): return http(f"http://127.0.0.1:{STORE}/_sim/{what}", b"" if post else None)


def ask(sql): return http(f"http://127.0.0.1:{PORT}/v1/query", sql.encode())


class Server:
    def __init__(self, program):
        self.temp = tempfile.TemporaryDirectory(prefix="overlap-")
        env = {"PATH": os.environ["PATH"], "AWS_ENDPOINT_URL": f"http://127.0.0.1:{STORE}", "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "y", "AWS_REGION": "us-east-1"}
        self.p = subprocess.Popen(["taskset", "-c", "0-2", program, "serve", "--listen", f"127.0.0.1:{PORT}", "--no-init", "--folder", a.folder, "--temp", self.temp.name, *a.options.split()], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(200):
            try: ask("select 1 as x"); break
            except OSError: time.sleep(.05)
        else: sys.exit(f"{program} doesn't start")
        # So that each query finds an engine that has started.
        self.together(["select 1 as x"] * 8, 0)
        sim("reset", True)

    def together(self, queries, gap):
        took, said = [0.0] * len(queries), [None] * len(queries)
        def one(i):
            time.sleep(gap * i)
            t = time.monotonic()
            try: said[i] = ask(queries[i])
            except OSError as e: said[i] = f"{e} {e.read()[:300] if hasattr(e, 'read') else ''}"
            took[i] = time.monotonic() - t
        all = [threading.Thread(target=one, args=(i,)) for i in range(len(queries))]
        for t in all: t.start()
        for t in all: t.join()
        return took, said

    def __enter__(self): return self

    def __exit__(self, *_):
        self.p.terminate()
        self.p.wait()
        self.temp.cleanup()


store = subprocess.Popen(["taskset", "-c", "3", a.s3sim, "--port", str(STORE), a.root], stdout=subprocess.DEVNULL)
bad = 0
try:
    time.sleep(.3)
    builds = dict(b.split("=", 1) for b in a.builds)
    only = a.only.split(",")
    # What the queries fetch one after the other, over a store without delays.
    right, least = {}, {}
    for case in only:
        with Server(next(iter(builds.values()))) as s:
            for q in dict.fromkeys(CASES[case][0]): right[q] = ask(q)
            least[case] = json.loads(sim("stats"))["bytes"]
    sim("set?" + a.net, True)
    print(f"{'case':<10} {'build':<8} {'median ms':>9} {'longest':>8} {'(median round':>14} {'longest)':>8} {'GB':>6} {'times':>6} {'requests':>8} {'at once':>7}")
    for case in only:
        queries, gap = CASES[case]
        runs = {b: [] for b in builds}
        for r in range(a.rounds):
            for b in (list(builds) if r % 2 == 0 else reversed(list(builds))):
                with Server(builds[b]) as s:
                    took, said = s.together(queries, gap)
                    st = json.loads(sim("stats"))
                for q, x in zip(queries, said):
                    if x != right[q]: bad += 1; print("WRONG", b, q[:40], x if isinstance(x, str) else "")
                runs[b].append((statistics.median(took) * 1000, max(took) * 1000, st))
        for b, xs in runs.items():
            best, st = min(xs, key=lambda x: x[0] + x[1]), {k: statistics.median(x[2][k] for x in xs) for k in ("bytes", "gets", "max_open")}
            print(f"{case:<10} {b:<8} {best[0]:>9.0f} {best[1]:>8.0f} {statistics.median(x[0] for x in xs):>14.0f} {statistics.median(x[1] for x in xs):>8.0f} {st['bytes'] / 1e9:>6.2f} {st['bytes'] / least[case]:>6.2f} {st['gets']:>8.0f} {st['max_open']:>7.0f}", flush=True)
finally:
    store.terminate()
sys.exit(bad > 0)
