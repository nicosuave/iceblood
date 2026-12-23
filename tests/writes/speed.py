"""Times statements that write, in iceblood and in DuckDB, on tables in the same Iceberg REST catalog.

    speed.py ICEBLOOD DIR [RUNS] [--only ENGINE] [--catalog NAME] [--store S3SIM_URL]

DIR has TPC-H's lineitem.parquet and orders.parquet. The catalog is that of ../polaris/up.sh. Each engine makes its
own tables, and at the end both are asked about both, so that a fast wrong answer shows. Times are of the whole
process for iceblood, and of the statement for DuckDB. With a simulator at S3SIM_URL its requests and bytes are
counted; what was written is measured by the sizes of the new files.
"""
import argparse, json, os, subprocess, tempfile, time, urllib.request
from duckdb_ext_dir import connect

a = argparse.ArgumentParser()
a.add_argument("ice"); a.add_argument("dir"); a.add_argument("runs", type=int, nargs="?", default=1)
a.add_argument("--only"); a.add_argument("--steps", default=""); a.add_argument("--catalog", default="lake"); a.add_argument("--store"); a.add_argument("--memory", type=int, default=10)
a = a.parse_args()
URI = os.environ.get("POLARIS", "http://127.0.0.1:8191/api/catalog")
SCOPE = "PRINCIPAL_ROLE:ALL"
L, O = f"'{a.dir}/lineitem.parquet'", f"'{a.dir}/orders.parquet'"
COLS = "l_orderkey bigint, l_partkey bigint, l_suppkey bigint, l_linenumber int, l_quantity decimal(15,2), l_extendedprice decimal(15,2), l_discount decimal(15,2), l_tax decimal(15,2), l_returnflag varchar, l_linestatus varchar, l_shipdate date, l_commitdate date, l_receiptdate date, l_shipinstruct varchar, l_shipmode varchar, l_comment varchar"
STEPS = [
    ("create table as, orders", "create table {s}.orders as select * from " + O),
    ("insert .. select, lineitem", "insert into {s}.lineitem select * from " + L),
    ("insert .. select, sorted", "insert into {s}.sorted select * from " + L + " where l_shipdate < date '1994-01-01' order by l_shipdate"),
    ("create table as, grouped", "create table {s}.sums as select l_orderkey, sum(l_extendedprice) as total, count(*) as n from {s}.lineitem group by l_orderkey"),
    ("delete, 1% everywhere", "delete from {s}.lineitem where l_partkey % 100 = 7"),
    ("delete, one month", "delete from {s}.lineitem where l_shipdate >= date '1995-03-01' and l_shipdate < date '1995-04-01'"),
    ("delete, one order", "delete from {s}.lineitem where l_orderkey = 7"),
    ("update, 1%", "update {s}.lineitem set l_discount = l_discount + 0.01, l_comment = 'changed' where l_suppkey % 100 = 3"),
    ("update, one order", "update {s}.orders set o_totalprice = 0 where o_orderkey = 39"),
    ("merge, 5% and new", "merge into {s}.orders t using (select o_orderkey * (case when o_orderkey % 2 = 0 then 1 else -1 end) as k, o_custkey as c, o_totalprice + 1 as p from " + O + " where o_orderkey % 20 < 2) u on t.o_orderkey = u.k when matched then update set o_totalprice = u.p when not matched then insert (o_orderkey, o_custkey, o_totalprice) values (u.k, u.c, u.p)"),
]
CHECKS = ["select count(*), sum(l_orderkey), sum(l_discount), sum(l_extendedprice), count(distinct l_comment) from {s}.lineitem",
          "select count(*), sum(o_orderkey), sum(o_totalprice), count(o_clerk) from {s}.orders",
          "select count(*), sum(l_orderkey), sum(l_extendedprice) from {s}.sorted", "select count(*), sum(total), sum(n) from {s}.sums"]


def store(what):
    if a.store:
        return json.load(urllib.request.urlopen(f"{a.store}/_sim/stats")) if what == "stats" else urllib.request.urlopen(urllib.request.Request(f"{a.store}/_sim/{what}", method="POST", data=b"")).read()


def token():
    b = f"grant_type=client_credentials&client_id=root&client_secret=s3cr3t&scope={SCOPE}".encode()
    return json.load(urllib.request.urlopen(f"{URI}/v1/oauth/tokens", b))["access_token"]


class Ice:
    name = "iceblood"
    init = f"""create secret (type iceberg, client_id 'root', client_secret 's3cr3t', oauth2_scope '{SCOPE}');
        attach '{a.catalog}' as c (type iceberg, uri '{URI}', access_delegation_mode 'none');"""
    name_of = tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False)
    name_of.write(init); name_of.close()

    def run(s, sql):
        p = subprocess.Popen([a.ice, "--init", s.name_of.name, "--memory", str(a.memory * 1000), sql], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        out, err = p.stdout.read(), p.stderr.read()
        _, code, u = os.wait4(p.pid, 0)
        s.peak = u.ru_maxrss / 1e6
        if code: raise RuntimeError(err.strip()[-600:])
        return [tuple(x.split(",")) for x in out.splitlines()[1:] if "time_us" not in x]


class Duck:
    name = "duckdb"

    def __init__(s):
        s.db = connect()
        s.db.execute(f"set memory_limit='{a.memory}GB'")
        # Each statement of iceblood is a process of its own, so what DuckDB read for the last one doesn't count either.
        s.db.execute("set enable_external_file_cache=false")
        s.db.execute("load httpfs") if a.store else None
        s.db.execute("create secret (type s3, key_id 'test', secret 'test', region 'us-east-1', endpoint '" + a.store.split("//")[1] + "', url_style 'path', use_ssl false)") if a.store else None
        s.db.execute(f"attach '{a.catalog}' as c (type iceberg, endpoint '{URI}', token '{token()}', access_delegation_mode 'none')")
        s.db.execute("use c.speed_duckdb")

    def run(s, sql):
        s.peak = 0
        return s.db.execute(sql).fetchall()


ice = Ice()
for s in ("speed_iceblood", "speed_duckdb"):
    ice.run(f"drop schema if exists c.{s} cascade"); ice.run(f"create schema c.{s}")
    for t in ("lineitem", "sorted"): ice.run(f"create table c.{s}.{t} ({COLS})")
engines = [e for e in (ice, Duck()) if a.only in (None, e.name)]
print(f"{'':32}" + "".join(f"{e.name:>12} s  GB in  MB out  gets puts  peak" for e in engines))
for what, sql in [x for x in STEPS if a.steps in x[0]]:
    line = f"{what:32}"
    for e in engines:
        store("reset"); t = time.time()
        try:
            e.run(sql.format(s=f"c.speed_{e.name}")); took = time.time() - t
        except Exception as x:
            line += f"{'failed':>12}   " + str(x).replace("\n", " ")[:160]; continue
        c = store("stats") or {}
        line += f"{took:12.2f} {c.get('bytes', 0)/1e9:7.2f} {c.get('received', 0)/1e6:7.0f} {c.get('gets', 0)+c.get('heads', 0):5} {c.get('writes', 0):4} {e.peak:5.1f}"
    print(line, flush=True)
for q in CHECKS:
    got = {(r.name, w.name): [str(float(x)) for x in r.run(q.format(s=f"c.speed_{w.name}"))[0]] for r in engines for w in engines}
    print("same" if len({tuple(v) for v in got.values()}) == 1 else f"DIFFERENT {got}", q[:60])
