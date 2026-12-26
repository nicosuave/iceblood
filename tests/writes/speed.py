"""Times statements that write, in iceblood and in DuckDB, on tables in the same Iceberg REST catalog.

    speed.py ICEBLOOD DIR [--only ENGINE] [--steps REGEX] [--catalog NAME] [--store S3SIM_URL] [--memory GB] [--large] [--format N]

DIR has TPC-H's lineitem.parquet and orders.parquet. The catalog is that of speed_catalog.sh. Each engine makes its
own tables, and at the end both are asked about both, so that a fast wrong answer shows. Times are of the whole
process for iceblood, and of the statement for DuckDB. With a simulator at S3SIM_URL its requests and bytes are
counted; what was written is measured by the sizes of the new files. The peak is that of the resident set, for DuckDB
since the statement began.

--large runs another list: lineitem as a plain, a partitioned and a sorted table, UPDATE and DELETE of 1% and 30%, MERGE,
and then queries by both engines on the tables of each. Statements that depend on a failed one are run all the same. --table takes only the
steps of one of these, plain, months or sorted, which saves space. --copies OUT runs COPY to files below OUT instead, without a catalog.

--shapes runs other statements on 20 million rows: texts, nested and wide rows, joins, windows, thousands of partitions, changes of most rows.

--files DIR is where the catalog keeps its tables on this machine: the new data and delete files of each statement are counted there. With
rest_catalog.py PORT DIR NAME and --open the tables are on a local disk. --codec has both write Zstandard or Snappy, whose defaults differ. --any-order lets DuckDB change the order of rows, as iceblood does without
ORDER BY. --rounds N takes the median of N runs of each COPY.
"""
import argparse, glob, json, os, re, subprocess, sys, tempfile, time, urllib.request
from duckdb_ext_dir import connect

a = argparse.ArgumentParser()
a.add_argument("ice"); a.add_argument("dir");
a.add_argument("--only"); a.add_argument("--steps", default=""); a.add_argument("--catalog", default="lake"); a.add_argument("--store"); a.add_argument("--memory", type=int, default=10); a.add_argument("--large", action="store_true"); a.add_argument("--shapes", action="store_true"); a.add_argument("--format", type=int, default=2)
a.add_argument("--table", default=""); a.add_argument("--copies"); a.add_argument("--files"); a.add_argument("--open", action="store_true"); a.add_argument("--any-order", action="store_true"); a.add_argument("--rounds", type=int, default=1); a.add_argument("--codec", default="")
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
SOME = f"(select * from {L} where l_orderkey < 20000000)"  # A third, 20 million rows.
SHAPES = [
    ("create table as, texts", "create table {s}.texts as select l_orderkey, l_linenumber, l_comment, l_comment || l_shipinstruct || l_orderkey as long, md5(l_orderkey::varchar || l_linenumber) as hash from " + SOME),
    ("create table as, nested", "create table {s}.nested as select l_orderkey, [l_partkey, l_suppkey, l_linenumber] as keys, {{'day': l_shipdate, 'mode': l_shipmode, 'price': l_extendedprice}} as sent, [l_comment, l_shipinstruct] as said from " + SOME),
    ("create table as, wide", "create table {s}.wide as select " + ", ".join(f"{x} as c{i}" for i, x in enumerate([f"(l_orderkey * {k} + l_partkey) % {m}" for k in range(1, 13) for m in (7, 5000, 1000003, 99999999977)] + [f"l_extendedprice * {k} / 7.0::double" for k in range(1, 13)] + [f"l_shipmode || (l_suppkey % {k})" for k in range(10, 22)])) + " from " + L + " where l_orderkey < 10000000"),
    ("create table as, join", "create table {s}.joined as select l.*, o_custkey, o_orderdate, o_orderpriority, o_comment from " + SOME + " l join " + O + " o on l_orderkey = o_orderkey"),
    ("create table as, windows", "create table {s}.ranked as select l_orderkey, l_linenumber, row_number() over (partition by l_suppkey order by l_shipdate, l_orderkey, l_linenumber) as nth from " + SOME),
    ("insert, 2526 partitions", "insert into {s}.days select * from " + SOME),
    ("insert, 64 buckets", "insert into {s}.buckets select * from " + SOME),
    ("insert, a table into another", "insert into {s}.again select * from {s}.buckets"),
    ("update, every row", "update {s}.again set l_discount = 0.02"),
    ("update from a join", "update {s}.again t set l_tax = 0.5 from (select o_orderkey from " + O + " where o_orderpriority = '1-URGENT') o where t.l_orderkey = o.o_orderkey"),
    ("merge, 90% and new", "merge into {s}.again t using (select l_orderkey * (case when l_orderkey % 10 = 0 then -1 else 1 end) as k, l_linenumber as n, l_quantity + 1 as q from " + SOME + ") u on t.l_orderkey = u.k and t.l_linenumber = u.n when matched then update set l_quantity = u.q when not matched then insert (l_orderkey, l_linenumber, l_quantity) values (u.k, u.n, u.q)"),
    ("delete, by a list of keys", "delete from {s}.again where l_orderkey in (select o_orderkey from " + O + " where o_custkey % 10 = 1)"),
    ("delete, half", "delete from {s}.again where l_orderkey % 2 = 0"),
]
MONTH = "select *, year(l_shipdate) as y, month(l_shipdate) as m from " + L
COPIES = [
    ("copy", f"copy (select * from {L}) to '{{o}}.parquet'"),
    ("copy, zstd", f"copy (select * from {L}) to '{{o}}.parquet' (compression zstd)"),
    ("copy, a file per thread", f"copy (select * from {L}) to '{{o}}' (format parquet, per_thread_output)"),
    ("copy, order by date and key", f"copy (select * from {L} order by l_shipdate, l_orderkey) to '{{o}}.parquet'"),
    ("copy, 21 directories", f"copy (select * from {L}) to '{{o}}' (format parquet, partition_by (l_shipmode, l_returnflag))"),
    ("copy, 84 directories", f"copy ({MONTH}) to '{{o}}' (format parquet, partition_by (y, m))"),
    ("copy, 2526 directories", f"copy (select * from {L}) to '{{o}}' (format parquet, partition_by (l_shipdate))"),
    ("copy, csv", f"copy {SOME} to '{{o}}.csv'"),
    ("copy, json", f"copy {SOME} to '{{o}}.json'"),
    ("copy, gzip", f"copy {SOME} to '{{o}}.parquet' (compression gzip)"),
    ("copy, lz4", f"copy {SOME} to '{{o}}.parquet' (compression lz4)"),
    ("copy, numbers", f"copy (select l_orderkey, l_partkey, l_suppkey, l_linenumber, l_quantity::double as q, l_extendedprice::double as p, (l_orderkey * 2654435761 + l_linenumber) % 1000000007 as h from {L}) to '{{o}}.parquet'"),
    ("copy, a tenth", f"copy (select * from {L} where l_partkey % 10 = 3) to '{{o}}.parquet'"),
    ("copy, aggregated", f"copy (select l_orderkey, sum(l_quantity) as q, max(l_comment) as c from {L} group by all) to '{{o}}.parquet'"),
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


def files(engine):
    """The Parquet and Puffin files of an engine's tables with their sizes."""
    return {f"{d}/{f}": os.path.getsize(f"{d}/{f}") for d, _, fs in os.walk(a.files) for f in fs if f"speed_{engine}" in d and f.endswith((".parquet", ".puffin"))} if a.files else {}


def token():
    b = f"grant_type=client_credentials&client_id=root&client_secret=s3cr3t&scope={SCOPE}".encode()
    return json.load(urllib.request.urlopen(f"{URI}/v1/oauth/tokens", b))["access_token"]


# A child's peak counts from that of the process that forks it, which here has held all that DuckDB took. So a small one starts iceblood.
STARTER = """import json, os, subprocess, sys
for line in sys.stdin:
    p = subprocess.Popen(json.loads(line), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out, err = p.stdout.read(), p.stderr.read()
    _, code, u = os.wait4(p.pid, 0); p.returncode = code
    print(json.dumps([out, err, code, u.ru_maxrss / 1e6]), flush=True)"""


class Ice:
    name = "iceblood"
    init = f"""attach '{a.catalog}' as c (type iceberg, uri '{URI}', authorization_type 'none');""" if a.open else f"""create secret (type iceberg, client_id 'root', client_secret 's3cr3t', oauth2_scope '{SCOPE}');
        attach '{a.catalog}' as c (type iceberg, uri '{URI}', access_delegation_mode 'none');"""
    name_of = tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False)
    name_of.write(init); name_of.close()

    starter = subprocess.Popen([sys.executable, "-c", STARTER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def run(s, sql):
        print(json.dumps([a.ice, "--init", s.name_of.name, "--memory", str(a.memory * 1000), sql]), file=s.starter.stdin, flush=True)
        out, err, code, s.peak = json.loads(s.starter.stdout.readline())
        if code: raise RuntimeError(err.strip()[-600:])
        return [tuple(x.split(",")) for x in out.splitlines()[1:] if "time_us" not in x]


class Duck:
    name = "duckdb"

    def __init__(s):
        s.db = connect()
        s.db.execute(f"set memory_limit='{a.memory}GB'")
        # Each statement of iceblood is a process of its own, so what DuckDB read for the last one doesn't count either.
        s.db.execute("set enable_external_file_cache=false")
        if a.any_order: s.db.execute("set preserve_insertion_order=false")
        if a.copies: return
        s.db.execute("load httpfs") if a.store else None
        s.db.execute("create secret (type s3, key_id 'test', secret 'test', region 'us-east-1', endpoint '" + a.store.split("//")[1] + "', url_style 'path', use_ssl false)") if a.store else None
        s.db.execute(f"attach '{a.catalog}' as c (type iceberg, endpoint '{URI}', " + ("authorization_type 'none')" if a.open else f"token '{token()}', access_delegation_mode 'none')"))
        s.db.execute("use c.speed_duckdb")

    def run(s, sql):
        open("/proc/self/clear_refs", "w").write("5")
        try: return s.db.execute(sql).fetchall()
        finally: s.peak = int(next(x for x in open("/proc/self/status") if x.startswith("VmHWM")).split()[1]) / 1e6


def copies():
    """Times each COPY, in turns, and compares the rows and the names of columns that both wrote."""
    engines = [Ice(), Duck()]
    for what, sql in [x for x in COPIES if re.search(a.steps, x[0])]:
        got = {e.name: [] for e in engines}; sums = {}
        for i in range(a.rounds):
            for e in engines if i % 2 == 0 else engines[::-1]:
                o = f"{a.copies}/{e.name}"
                subprocess.run(["rm", "-rf", o, *glob.glob(o + ".*")]); warm(sql); t = time.time()
                e.run(sql.format(o=o)); took = time.time() - t
                made = [f"{d}/{f}" for d, _, fs in os.walk(o) for f in fs] or glob.glob(o + ".*")
                got[e.name].append((took, e.peak, sum(map(os.path.getsize, made)), len(made)))
                rel = f"read_parquet({made}, hive_partitioning = false)" if made[0].endswith(".parquet") else f"'{made[0]}'"
                if i == 0: sums[e.name] = engines[1].db.execute(f"select count(*), sum(hash(x)) from (select * from {rel}) x").fetchall()
                subprocess.run(["rm", "-rf", o, *glob.glob(o + ".*")])
        print(f"{what:32}" + "".join(f"  {n}: {sorted(g)[len(g) // 2][0]:6.2f} s ({min(g)[0]:.2f} to {max(g)[0]:.2f}) {max(x[1] for x in g):5.1f} GB peak {g[0][2] / 1e6:6.0f} MB {g[0][3]:4} files" for n, g in got.items()) + ("" if sums["iceblood"] == sums["duckdb"] else f"  DIFFERENT {sums}"), flush=True)


if a.copies:
    if a.open or a.files: raise SystemExit("--copies has no catalog")
    Ice.init = ""; open(Ice.name_of.name, "w").close(); copies(); raise SystemExit
WITH = f"'format-version' = '{a.format}'" + (f", 'write.parquet.compression-codec' = '{a.codec}'" if a.codec else "")
ice = Ice()
for s in ("speed_iceblood", "speed_duckdb"):
    ice.run(f"drop schema if exists c.{s} cascade"); ice.run(f"create schema c.{s}")
    for t, how in (("lineitem", ""), ("sorted", ""), ("months", MONTHS), ("days", "partitioned by (l_shipdate)"), ("buckets", "partitioned by (bucket(64, l_orderkey))"), ("again", "")): ice.run(f"create table c.{s}.{t} ({COLS}) {how} with ({WITH})")
if a.codec: SHAPES = [(x, re.sub(r"^(create table \{s\}\.\w+) as", rf"\1 with ({WITH}) as", q)) for x, q in SHAPES]
engines = [e for e in (ice, Duck()) if a.only in (None, e.name)]
print(f"{'':32}" + "".join(f"{e.name:>12} s  GB in  MB out  gets puts  peak  new MB files" for e in engines))
for what, sql in [x for x in (SHAPES if a.shapes else LARGE if a.large else STEPS) if re.search(a.steps, x[0]) and "{s}." + a.table in x[1]]:
    line = f"{what:32}"
    for e in engines:
        warm(sql); store("reset"); old = files(e.name); t = time.time()
        try:
            e.run(sql.format(s=f"c.speed_{e.name}", v=a.format)); took = time.time() - t
        except Exception as x:
            line += f"{'failed':>12}   " + str(x).replace("\n", " ")[:160]; continue
        c = store("stats") or {}; new = [n for f, n in files(e.name).items() if f not in old]
        line += f"{took:12.2f} {c.get('bytes', 0)/1e9:7.2f} {c.get('received', 0)/1e6:7.0f} {c.get('gets', 0)+c.get('heads', 0):5} {c.get('writes', 0):4} {e.peak:5.1f} {sum(new)/1e6:7.0f} {len(new):5}"
    print(line, flush=True)
if a.large:
    # The tables that the steps filled.
    tables = [t for t in ("plain", "months", "sorted") if a.table in t and any(re.search(a.steps, what) and f"{{s}}.{t}" in sql for what, sql in LARGE)]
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
if a.shapes: CHECKS = ["select count(*), " + x + " from {s}." + t for t, x in (("texts", "sum(l_orderkey), sum(length(long)), count(distinct hash)"), ("nested", "sum(keys[2]), sum(sent.price), sum(length(said[1]))"), ("wide", "sum(c1), sum(c47), sum(length(c70))"),
    ("joined", "sum(o_custkey), sum(length(o_comment)), sum(l_tax)"), ("ranked", "sum(l_orderkey * nth)"), ("days", "sum(l_orderkey), count(distinct l_shipdate)"), ("buckets", "sum(l_orderkey), sum(l_tax)"), ("again", "sum(l_orderkey), sum(l_tax), sum(l_discount), sum(l_quantity)")) if any(re.search(a.steps, w) and "{s}." + t in q for w, q in SHAPES)]
for q in CHECKS:
    got = {(r.name, w.name): [str(float(x or 0)) if x != 'NULL' else '0.0' for x in r.run(q.format(s=f"c.speed_{w.name}"))[0]] for r in engines for w in engines}
    print("same" if len({tuple(v) for v in got.values()}) == 1 else f"DIFFERENT {got}", q[:60])
