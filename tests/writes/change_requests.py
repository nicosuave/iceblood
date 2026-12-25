#!/usr/bin/env python3
"""change_requests.py [--rows N] [--rounds N] [--net SETTINGS].. [--sizes] LINEITEM_PARQUET NAME=ICEBLOOD..: the requests that UPDATE, MERGE and DELETE send to a store.

Makes a table of LINEITEM_PARQUET's first rows with iceblood and one with DuckDB, in the catalog and the store of `speed_catalog.sh`. Each build and DuckDB
then change 1% and 30% of the rows, merge 5% and delete 1%, in random order, and roll back. Prints the median time and the GETs, writes and MB
read. `--sizes` adds how many GETs were shorter than 64 KiB, 1, 4 and 8 MiB. `--net` sets the simulator, several times if need be. New files are not removed.
Without `--net`: 20 ms and 90 MB/s a connection, and a home connection with 182 to 272 ms, 25 MB/s a connection and 66 in all. Needs duckdb."""
import argparse, collections, json, os, random, statistics, subprocess, sys, tempfile, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from duckdb_ext_dir import connect

STORE, CATALOG = "http://127.0.0.1:9100", "http://127.0.0.1:8191/api/catalog"
NETS = ["latency-us=20000&jitter-us=0&conn-mbps=90&total-mbps=0", "latency-us=182000&jitter-us=90000&conn-mbps=25&total-mbps=66"]
SIZES = [("<64K", 1 << 16), ("<1M", 1 << 20), ("<4M", 1 << 22), ("<8M", 1 << 23), ("8M+", 1 << 62)]
a = argparse.ArgumentParser(); a.add_argument("file"); a.add_argument("builds", nargs="+"); a.add_argument("--rows", type=int, default=20_000_000)
a.add_argument("--rounds", type=int, default=3); a.add_argument("--net", action="append"); a.add_argument("--sizes", action="store_true"); a = a.parse_args()
builds = dict(b.split("=", 1) for b in a.builds)
http = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(what): return http.open(f"{STORE}/_sim/{what}").read().decode()
def post(what): return http.open(urllib.request.Request(f"{STORE}/_sim/{what}", method="POST", data=b"")).read()


form = b"grant_type=client_credentials&client_id=root&client_secret=s3cr3t&scope=PRINCIPAL_ROLE:ALL"
token = json.loads(http.open(f"{CATALOG}/v1/oauth/tokens", form).read())["access_token"]
init = tempfile.NamedTemporaryFile("w", suffix=".sql")
init.write(f"create secret (type iceberg, client_id 'root', client_secret 's3cr3t', oauth2_scope 'PRINCIPAL_ROLE:ALL'); "
           f"attach 'lake' as c (type iceberg, uri '{CATALOG}', access_delegation_mode 'none');"); init.flush()
duck = connect()
duck.execute("load httpfs; set enable_external_file_cache = false; set preserve_insertion_order = false; set memory_limit = '6GB'")
duck.execute(f"create secret (type s3, key_id 'test', secret 'test', region 'us-east-1', endpoint '{STORE.split('//')[1]}', url_style 'path', use_ssl false)")
duck.execute(f"attach 'lake' as c (type iceberg, endpoint '{CATALOG}', token '{token}', access_delegation_mode 'none')")


def run(who, sql, undo=False):
    if who == "duckdb":
        if undo: duck.execute("begin")
        duck.execute(sql)
        if undo: duck.execute("rollback")
        return
    p = subprocess.run([builds[who], "--init", init.name, "--memory", "6000", f"begin; {sql}; rollback" if undo else sql], capture_output=True, text=True)
    if p.returncode: sys.exit(p.stderr[-2000:])


rows = f"(select * from '{os.path.abspath(a.file)}' limit {a.rows})"
new = f"(select l_orderkey * (case when l_orderkey % 2 = 0 then 1 else -1 end) as k, l_linenumber as n, l_quantity + 1 as q, l_shipdate as d from {rows} where l_orderkey % 40 < 2)"
STATEMENTS = [
    ("update 1%", "update {t} set l_discount = l_discount + 0.01 where l_partkey % 100 = 13"),
    ("update 30%", "update {t} set l_discount = l_discount + 0.01, l_comment = 'changed' where l_suppkey % 10 in (4, 5, 6)"),
    ("merge 5%", "merge into {t} t using " + new + " u on t.l_orderkey = u.k and t.l_linenumber = u.n when matched then update set l_quantity = u.q "
                 "when not matched then insert (l_orderkey, l_linenumber, l_quantity, l_shipdate) values (u.k, u.n, u.q, u.d)"),
    ("delete 1%", "delete from {t} where l_partkey % 100 = 7")]
first = next(iter(builds))
post("set?latency-us=0&jitter-us=0&conn-mbps=0&total-mbps=0")
run(first, "drop schema if exists c.requests cascade"); run(first, "create schema c.requests")
for w in ("iceblood", "duckdb"): run(first if w == "iceblood" else w, f"create table c.requests.{w} as select * from {rows}")
for net in a.net or NETS:
    post("set?" + net); print(net, flush=True); took = collections.defaultdict(list); sizes = collections.defaultdict(collections.Counter)
    for _ in range(a.rounds):
        for what, sql in STATEMENTS:
            for w in ("iceblood", "duckdb"):
                for r in random.sample([*builds, "duckdb"], len(builds) + 1):
                    with open(a.file, "rb") as f:
                        while f.read(1 << 24): pass
                    post("reset"); t = time.time(); run(r, sql.format(t=f"c.requests.{w}"), undo=True); t = time.time() - t
                    s = json.loads(get("stats")); took[what, w, r].append((t, s["gets"], s["writes"], s["bytes"] / 1e6))
                    for line in get("log").splitlines():
                        _, method, _, _, n = line.rsplit(" ", 4)
                        if method == "GET": sizes[what, w, r][next(k for k, most in SIZES if int(n) < most)] += 1
    for (what, w, r), x in sorted(took.items(), key=lambda k: ([s[0] for s in STATEMENTS].index(k[0][0]), k[0][1] != "iceblood")):
        t, gets, writes, mb = (statistics.median(v[i] for v in x) for i in range(4))
        print(f"  {what:10} table by {w:8} {r:8} {t:6.2f} s {gets:5.0f} GETs {writes:3.0f} writes {mb:5.0f} MB read"
              + ("  " + " ".join(f"{k} {sizes[what, w, r][k] / a.rounds:.0f}" for k, _ in SIZES) if a.sizes else ""), flush=True)
