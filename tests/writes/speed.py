"""Times statements that write, in iceblood and in DuckDB, on tables in the same Iceberg REST catalog.

    speed.py ICEBLOOD DIR [--only ENGINE] [--steps WORD] [--catalog NAME] [--store S3SIM_URL] [--memory GB] [--large] [--format N]

DIR has TPC-H's lineitem.parquet and orders.parquet. The catalog is that of speed_catalog.sh. Each engine makes its
own tables, and at the end both are asked about both, so that a fast wrong answer shows. Times are of the whole
process for iceblood, and of the statement for DuckDB. With a simulator at S3SIM_URL its requests and bytes are
counted; what was written is measured by the sizes of the new files. The peak is that of the resident set, for DuckDB
since the statement began.

--large runs another list: lineitem as a plain, a partitioned and a sorted table, UPDATE and DELETE of 1% and 30%, MERGE,
and then queries by both engines on the tables of each. Statements that depend on a failed one are run all the same.
"""
import argparse, json, os, subprocess, tempfile, time, urllib.request
from duckdb_ext_dir import connect

a = argparse.ArgumentParser()
a.add_argument("ice"); a.add_argument("dir");
a.add_argument("--only"); a.add_argument("--steps", default=""); a.add_argument("--catalog", default="lake"); a.add_argument("--store"); a.add_argument("--memory", type=int, default=10); a.add_argument("--large", action="store_true"); a.add_argument("--format", type=int, default=2)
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
MONTHS = "partitioned by (month(l_shipdate))"
LARGE = [
    ("create table as", "create table {s}.plain with ('format-version' = '{v}') as select * from " + L),
    ("insert, partitioned by month", "insert into {s}.months select * from " + L),
    ("insert, order by date and key", "insert into {s}.sorted select * from " + L + " order by l_shipdate, l_orderkey"),
    ("delete 1%", "delete from {s}.plain where l_partkey % 100 = 7"),
    ("delete 30%", "delete from {s}.plain where l_suppkey % 10 < 3"),
    ("update 1%", "update {s}.plain set l_discount = l_discount + 0.01 where l_partkey % 100 = 13"),
    ("update 30%", "update {s}.plain set l_discount = l_discount + 0.01, l_comment = 'changed' where l_suppkey % 10 in (4, 5, 6)"),
    ("merge, 5% and new", "merge into {s}.plain t using (select l_orderkey * (case when l_orderkey % 2 = 0 then 1 else -1 end) as k, l_linenumber as n, l_quantity + 1 as q, l_shipdate as d from " + L + " where l_orderkey % 40 < 2) u on t.l_orderkey = u.k and t.l_linenumber = u.n when matched then update set l_quantity = u.q when not matched then insert (l_orderkey, l_linenumber, l_quantity, l_shipdate) values (u.k, u.n, u.q, u.d)"),
    ("partitioned: delete 1%", "delete from {s}.months where l_partkey % 100 = 7"),
    ("partitioned: update 1%", "update {s}.months set l_discount = l_discount + 0.01 where l_partkey % 100 = 13"),
    ("partitioned: update 30%", "update {s}.months set l_discount = l_discount + 0.01, l_comment = 'changed' where l_suppkey % 10 in (4, 5, 6)"),
]
READS = [
    ("Q1", "select l_returnflag, l_linestatus, sum(l_quantity), sum(l_extendedprice), sum(l_extendedprice * (1 - l_discount)), avg(l_quantity), count(*) from {t} where l_shipdate <= date '1998-09-02' group by all order by all"),
    ("Q6", "select sum(l_extendedprice * l_discount) from {t} where l_shipdate >= date '1994-01-01' and l_shipdate < date '1995-01-01' and l_discount between 0.05 and 0.07 and l_quantity < 24"),
    ("one month", "select sum(l_quantity), count(distinct l_suppkey), max(l_comment) from {t} where l_shipdate >= date '1995-03-01' and l_shipdate < date '1995-04-01'"),
    ("one order", "select sum(l_quantity), count(*) from {t} where l_orderkey = 7"),
]
CHECKS = ["select count(*), sum(l_orderkey), sum(l_discount), sum(l_extendedprice), count(distinct l_comment) from {s}.lineitem",
          "select count(*), sum(o_orderkey), sum(o_totalprice), count(o_clerk) from {s}.orders",
          "select count(*), sum(l_orderkey), sum(l_extendedprice) from {s}.sorted", "select count(*), sum(total), sum(n) from {s}.sums"]


def warm(sql):
    """Has the machine hold the source files that `sql` reads, and write out what the statement before left."""
    os.sync()
    for f in (L, O):
        if f not in sql: continue
        with open(f[1:-1], "rb", buffering=0) as x:
            while x.readinto(BUFFER): pass


BUFFER = bytearray(1 << 24)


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
        open("/proc/self/clear_refs", "w").write("5")
        try: return s.db.execute(sql).fetchall()
        finally: s.peak = int(next(x for x in open("/proc/self/status") if x.startswith("VmHWM")).split()[1]) / 1e6


ice = Ice()
for s in ("speed_iceblood", "speed_duckdb"):
    ice.run(f"drop schema if exists c.{s} cascade"); ice.run(f"create schema c.{s}")
    for t, how in (("lineitem", ""), ("sorted", ""), ("months", MONTHS)): ice.run(f"create table c.{s}.{t} ({COLS}) {how} with ('format-version' = '{a.format}')")
engines = [e for e in (ice, Duck()) if a.only in (None, e.name)]
print(f"{'':32}" + "".join(f"{e.name:>12} s  GB in  MB out  gets puts  peak" for e in engines))
for what, sql in [x for x in (LARGE if a.large else STEPS) if a.steps in x[0]]:
    line = f"{what:32}"
    for e in engines:
        warm(sql); store("reset"); t = time.time()
        try:
            e.run(sql.format(s=f"c.speed_{e.name}", v=a.format)); took = time.time() - t
        except Exception as x:
            line += f"{'failed':>12}   " + str(x).replace("\n", " ")[:160]; continue
        c = store("stats") or {}
        line += f"{took:12.2f} {c.get('bytes', 0)/1e9:7.2f} {c.get('received', 0)/1e6:7.0f} {c.get('gets', 0)+c.get('heads', 0):5} {c.get('writes', 0):4} {e.peak:5.1f}"
    print(line, flush=True)
if a.large:
    # The tables that the steps filled.
    tables = [t for t in ("plain", "months", "sorted") if any(a.steps in what and f"{{s}}.{t}" in sql for what, sql in LARGE)]
    CHECKS = ["select count(*), sum(l_orderkey), sum(l_discount), sum(l_quantity), count(distinct l_comment) from {s}." + t for t in tables]
    for t in tables:
        for what, q in READS:
            line = f"{t + ', ' + what:32}"
            for r in engines:
                for w in engines:
                    store("reset"); took = []
                    try:
                        for _ in range(3): b = time.time(); r.run(q.format(t=f"c.speed_{w.name}.{t}")); took.append(time.time() - b)
                    except Exception as x: line += f"  {r.name} on {w.name}'s: failed " + str(x).replace("\n", " ")[:80]; continue
                    line += f"  {r.name} on {w.name}'s: {sorted(took)[1]:.2f} s {(store('stats') or {}).get('bytes', 0)/3e6:.0f} MB"
            print(line, flush=True)
for q in CHECKS:
    got = {(r.name, w.name): [str(float(x or 0)) if x != 'NULL' else '0.0' for x in r.run(q.format(s=f"c.speed_{w.name}"))[0]] for r in engines for w in engines}
    print("same" if len({tuple(v) for v in got.values()}) == 1 else f"DIFFERENT {got}", q[:60])
