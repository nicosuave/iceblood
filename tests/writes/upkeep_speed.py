"""Times the writes that touch few rows of many files, and maintenance, in iceblood, DuckDB and Spark, on copies of one table in one REST catalog.

    upkeep_speed.py ICEBLOOD DIR [--store S3SIM_URL] [--engines iceblood,duckdb,spark] [--steps REGEX] [--memory GB] [--format N] [--file-mb N] [--orders N]

DIR has TPC-H's lineitem.parquet and orders.parquet. iceblood makes the tables, so that all engines begin with the same files, of --file-mb each: the order keys that a
statement changes are spread over all of them. With --store the catalog is that of speed_catalog.sh, and requests and bytes are those that the simulator counted. Without it
the tables are on the local disk, in Iceberg's own REST catalog (../spark/lab.py), and only the size of new files is known, and how many files are gone. DuckDB has no rewrite_manifests, and neither it nor Spark has
ON CONFLICT on Iceberg tables: they run the MERGE that means the same. Times are of the whole process for iceblood, and of the statement in a warm session for the others.
At the end DuckDB compares the rows of all tables.
Needs `pip install pyspark==4.1.4 duckdb==2.0.1 duckdb-core-ext-iceberg duckdb-core-ext-avro` and Java for Spark. The peak of the resident set is that since the statement began;
Spark's has what its heap grew to before.
"""
import argparse, glob, json, os, re, shutil, socket, subprocess, sys, tempfile, time, urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "spark"))
from duckdb_ext_dir import connect

a = argparse.ArgumentParser()
a.add_argument("ice"); a.add_argument("dir"); a.add_argument("--store"); a.add_argument("--engines", default="iceblood,duckdb,spark"); a.add_argument("--steps", default=""); a.add_argument("--memory", type=int, default=5)
a.add_argument("--format", default="2"); a.add_argument("--file-mb", type=int, default=32); a.add_argument("--orders", type=int, default=60_000_000); a.add_argument("--work", default=tempfile.gettempdir()); a.add_argument("--rounds", type=int, default=20)
a = a.parse_args()
W = tempfile.mkdtemp(prefix="upkeep-", dir=a.work)
L, O = f"read_parquet('{a.dir}/lineitem.parquet')", f"read_parquet('{a.dir}/orders.parquet')"
KEYS = 5000  # Of 15 million orders at scale factor 10, about four lines each.
S3 = ("test", "test")
SCOPE = "PRINCIPAL_ROLE:ALL"

# {k} is a small Parquet file of order keys, {n} the number of a round.
COPY = "k bigint, n int, q decimal(15,2), note varchar"
STEPS = [
    ("delete, 5,000 keys", "delete from {t} where l_orderkey in (select k from {k1})"),
    ("delete, no key", "delete from {t} where l_partkey % 20000 = 7"),
    ("update, 5,000 keys", "update {t} set l_quantity = l_quantity + 1, l_comment = 'changed' where l_orderkey in (select k from {k2})"),
    ("update, no key", "update {t} set l_discount = 0.5 where l_partkey % 20000 = 11"),
    ("merge, 5,000 orders and new", "merge into {t} t using {rows1} u on t.l_orderkey = u.k and t.l_linenumber = u.n when matched then update set l_quantity = u.q, l_comment = u.note when not matched then insert (l_orderkey, l_linenumber, l_quantity, l_comment) values (u.k, u.n, u.q, u.note)"),
    ("merge, delete and update", "merge into {t} t using {rows2} u on t.l_orderkey = u.k and t.l_linenumber = u.n when matched and u.n = 1 then delete when matched then update set l_quantity = u.q when not matched then insert (l_orderkey, l_linenumber, l_quantity, l_comment) values (u.k, u.n, u.q, u.note)"),
    ("upsert, 5,000 old and 5,000 new", {"iceblood": "insert into {o} select k, 1, 'O', q, date '1999-01-01', '5-LOW', 'clerk', 0, note from {orders1} on conflict (o_orderkey) do update set o_totalprice = excluded.o_totalprice, o_comment = excluded.o_comment",
        "": "merge into {o} t using {orders1} u on t.o_orderkey = u.k when matched then update set o_totalprice = u.q, o_comment = u.note when not matched then insert (o_orderkey, o_custkey, o_orderstatus, o_totalprice, o_orderdate, o_orderpriority, o_clerk, o_shippriority, o_comment) values (u.k, 1, 'O', u.q, date '1999-01-01', '5-LOW', 'clerk', 0, u.note)"}),
    ("rounds of update, 200 keys", ["update {t} set l_tax = 0.01 where l_orderkey in (select k from {k3} where n = %d)" % i for i in range(a.rounds)]),
    ("read after them", "select count(*), sum(l_orderkey), sum(l_quantity), sum(l_tax), sum(l_discount), count(l_comment) from {t}"),
    ("compact, small files", {"iceblood": "call c.system.rewrite_data_files('{s}.small')", "duckdb": "call iceberg_rewrite_data_files('{t:small}')", "spark": "call c.system.rewrite_data_files('{s}.small')"}),
    ("compact, files with deletes", {"iceblood": "call c.system.rewrite_data_files(table => '{s}.lineitem', options => map('rewrite-all', 'true'))", "duckdb": "call iceberg_rewrite_data_files('{t}', rewrite_all => true)",
        "spark": "call c.system.rewrite_data_files(table => '{s}.lineitem', options => map('rewrite-all', 'true'))"}),
    ("rewrite manifests", {"iceblood": "call c.system.rewrite_manifests('{s}.lineitem')", "spark": "call c.system.rewrite_manifests('{s}.lineitem')"}),
    ("expire snapshots", {"iceblood": "call c.system.expire_snapshots(table => '{s}.lineitem', older_than => timestamp '2100-01-01', retain_last => 1)", "duckdb": "call iceberg_expire_snapshots('{t}', older_than => timestamp '2100-01-01', retain_last => 1)",
        "spark": "call c.system.expire_snapshots(table => '{s}.lineitem', older_than => timestamp '2100-01-01 00:00:00', retain_last => 1)"}),
    ("read after that", "select count(*), sum(l_orderkey), sum(l_quantity), sum(l_tax), sum(l_discount), count(l_comment) from {t}"),
]


def keys():
    """The Parquet files of changes: orders far apart from each other, the same in every run."""
    c = connect(); top = min(a.orders, 60_000_000)
    pick = lambda salt, n: f"(select o_orderkey as k from {O} where o_orderkey < {top} order by hash(o_orderkey + {salt}) limit {n})"
    made = {"k1": f"select k from {pick(1, KEYS)}", "k2": f"select k from {pick(2, KEYS)}", "k3": f"select k, (row_number() over (order by hash(k)) % {a.rounds})::int as n from {pick(3, 200 * a.rounds)}"}
    for i in (1, 2):
        # Every other order is new.
        made[f"rows{i}"] = f"select case when k % 2 = 0 then k else k + 100000000 end as k, n::int as n, (k % 50)::decimal(15,2) as q, 'merged ' || k as note from {pick(3 + i, KEYS)}, range(1, 4) r(n)"
    made["orders1"] = f"select k, (k % 1000)::decimal(15,2) as q, 'upserted ' || k as note from (from {pick(6, KEYS)} union all select k + 200000000 from {pick(7, KEYS)})"
    for name, q in made.items(): c.execute(f"copy ({q}) to '{W}/{name}.parquet'")
    return list(made)


def store(what):
    if a.store: return json.load(urllib.request.urlopen(f"{a.store}/_sim/stats")) if what == "stats" else urllib.request.urlopen(urllib.request.Request(f"{a.store}/_sim/{what}", method="POST", data=b"")).read()


def catalog():
    """Where the catalog is. Without a store this starts Iceberg's own."""
    if a.store: return os.environ.get("POLARIS", "http://127.0.0.1:8191/api/catalog")
    import atexit, lab
    with socket.socket() as k: k.bind(("127.0.0.1", 0)); port = k.getsockname()[1]
    env = {**os.environ, "CATALOG_WAREHOUSE": W + "/lake", "CATALOG_URI": f"jdbc:sqlite:{W}/catalog.db", "CATALOG_JDBC_SCHEMA__VERSION": "V1", "CATALOG_REST_PORT": str(port)}
    log = open(W + "/catalog.log", "w"); p = subprocess.Popen(["java", "-cp", lab.jars() + "/catalog/*", "org.apache.iceberg.rest.RESTCatalogServer"], env=env, stdout=log, stderr=log); atexit.register(p.kill)
    for _ in range(100):
        try: urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/config").read(); return f"http://127.0.0.1:{port}"
        except OSError: time.sleep(.2)
    raise SystemExit("the catalog did not start, see " + W)


URI = catalog()


# Starts iceblood from a small process, as the peak of a child is at least that of its parent when it forked.
STARTER = """import json, os, subprocess, sys
for line in sys.stdin:
    p = subprocess.Popen(json.loads(line), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out, err = p.stdout.read(), p.stderr.read()
    _, code, u = os.wait4(p.pid, 0); p.returncode = code
    print(json.dumps([out, err, code, u.ru_maxrss / 1e6]), flush=True)"""


def peak_of(pid): return int(next(x for x in open(f"/proc/{pid}/status") if x.startswith("VmHWM")).split()[1]) / 1e6


class Ice:
    name = "iceblood"

    def __init__(s):
        s.init = W + "/init.sql"
        s.starter = subprocess.Popen([sys.executable, "-c", STARTER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        open(s.init, "w").write(f"""create secret (type iceberg, client_id 'root', client_secret 's3cr3t', oauth2_scope '{SCOPE}'); attach 'lake' as c (type iceberg, uri '{URI}', access_delegation_mode 'none');""" if a.store
                                else f"attach 'lake' as c (type iceberg, uri '{URI}', authorization_type 'none');")

    def run(s, sql):
        print(json.dumps([a.ice, "--init", s.init, "--memory", str(a.memory * 1000), "--temp", W + "/temp", sql]), file=s.starter.stdin, flush=True)
        out, err, code, s.peak = json.loads(s.starter.stdout.readline())
        if code: raise RuntimeError(err.strip()[-600:])
        return [x.split(",") for x in out.splitlines()[1:] if "time_us" not in x]


class Duck:
    name = "duckdb"

    def __init__(s):
        s.db = connect(); s.db.execute(f"set memory_limit='{a.memory}GB'"); s.db.execute(f"set temp_directory='{W}/temp'"); s.db.execute("set enable_external_file_cache=false")
        if a.store:
            s.db.execute("load httpfs"); s.db.execute(f"create secret (type s3, key_id '{S3[0]}', secret '{S3[1]}', region 'us-east-1', endpoint '{a.store.split('//')[1]}', url_style 'path', use_ssl false)")
            b = f"grant_type=client_credentials&client_id=root&client_secret=s3cr3t&scope={SCOPE}".encode(); token = json.load(urllib.request.urlopen(f"{URI}/v1/oauth/tokens", b))["access_token"]
        s.db.execute(f"attach 'lake' as c (type iceberg, endpoint '{URI}', " + (f"token '{token}', access_delegation_mode 'none')" if a.store else "authorization_type 'none')"))

    def run(s, sql):
        open("/proc/self/clear_refs", "w").write("5")
        try: return s.db.execute(sql).fetchall()
        finally: s.peak = peak_of("self")


class Spark:
    name = "spark"

    def __init__(s):
        import lab, logging
        from pyspark.sql import SparkSession
        J = lab.jars(); logging.getLogger("SQLQueryContextLogger").disabled = True
        c = {"jars": ",".join(glob.glob(J + "/iceberg-*.jar")), "sql.extensions": "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions", "sql.catalog.c": "org.apache.iceberg.spark.SparkCatalog", "sql.catalog.c.type": "rest", "sql.catalog.c.uri": URI,
             "sql.catalog.c.cache-enabled": "false", "driver.memory": f"{a.memory}g", "ui.enabled": "false", "sql.session.timeZone": "UTC", "driver.bindAddress": "127.0.0.1", "driver.host": "127.0.0.1", "log.level": "OFF", "ui.showConsoleProgress": "false", "local.dir": W + "/temp",
             "sql.shuffle.partitions": "8"}
        if a.store: c |= {"sql.catalog.c.credential": "root:s3cr3t", "sql.catalog.c.scope": SCOPE, "sql.catalog.c.warehouse": "lake", "sql.catalog.c.header.X-Iceberg-Access-Delegation": "", "sql.catalog.c.io-impl": "org.apache.iceberg.aws.s3.S3FileIO", "sql.catalog.c.s3.endpoint": a.store,
                          "sql.catalog.c.s3.path-style-access": "true", "sql.catalog.c.s3.access-key-id": S3[0], "sql.catalog.c.s3.secret-access-key": S3[1], "sql.catalog.c.client.region": "us-east-1"}
        b = SparkSession.builder.master("local[4]")
        for k, v in c.items(): b = b.config("spark." + k, v)
        s.s = b.getOrCreate(); s.s.sparkContext.setLogLevel("OFF")
        s.pid = next(int(p) for p in os.listdir("/proc") if p.isdigit() and os.path.exists(f"/proc/{p}/cmdline") and b"SparkSubmit" in open(f"/proc/{p}/cmdline", "rb").read())
        # Classes are loaded before anything is timed.
        s.run("select count(*), sum(x) from (select id % 7 as g, count(*) as x from range(1000000) group by 1)")

    def run(s, sql):
        open(f"/proc/{s.pid}/clear_refs", "w").write("5")
        try: return [tuple(r) for r in s.s.sql(sql).collect()]
        except Exception as e: raise RuntimeError(re.sub(r"\s+", " ", str(e))[:600]) from None
        finally: s.peak = peak_of(s.pid)


NAMES = keys()
ice = Ice(); ENGINES = [e() for e in (Ice, Duck, Spark) if e.name in a.engines.split(",")]
judge = next((e for e in ENGINES if e.name == "duckdb"), None) or Duck()


def files(engine):
    if a.store: return {}
    return {f"{d}/{f}": os.path.getsize(f"{d}/{f}") for d, _, fs in os.walk(W + "/lake") for f in fs if f"up_{engine}" in d and f.endswith((".parquet", ".puffin", ".avro", ".json"))}


def text(sql, e):
    s = f"up_{e.name}"; inner = lambda n: f"parquet.`{W}/{n}.parquet`" if e.name == "spark" else f"read_parquet('{W}/{n}.parquet')"
    sql = sql.replace("{t:small}", f"c.{s}.small").replace("{t}", f"c.{s}.lineitem").replace("{o}", f"c.{s}.orders").replace("{s}", s)
    for n in NAMES: sql = sql.replace("{" + n + "}", inner(n))
    return sql


PROPS = f"'format-version' = '{a.format}', 'write.delete.mode' = 'merge-on-read', 'write.update.mode' = 'merge-on-read', 'write.merge.mode' = 'merge-on-read', 'write.parquet.compression-codec' = 'zstd', 'write.target-file-size-bytes' = '%d'"
for e in ENGINES:
    s = f"up_{e.name}"; ice.run(f"drop schema if exists c.{s} cascade"); ice.run(f"create schema c.{s}")
    # DuckDB makes no folders.
    for t in ("lineitem", "orders", "small") if not a.store else (): os.makedirs(f"{W}/lake/{s}/{t}/data", exist_ok=True); os.makedirs(f"{W}/lake/{s}/{t}/metadata", exist_ok=True)
    ice.run(f"create table c.{s}.lineitem with ({PROPS % (a.file_mb << 20)}) as select * from {L} where l_orderkey < {a.orders}")
    ice.run(f"create table c.{s}.orders ({'o_orderkey bigint primary key' if e.name == 'iceblood' else 'o_orderkey bigint not null'}, o_custkey bigint, o_orderstatus varchar, o_totalprice decimal(15,2), o_orderdate date, o_orderpriority varchar, o_clerk varchar, o_shippriority int, o_comment varchar) with ({PROPS % (a.file_mb << 20)})")
    ice.run(f"insert into c.{s}.orders select * from {O} where o_orderkey < {a.orders}")
    ice.run(f"create table c.{s}.small with ({PROPS % (1 << 20)}) as select * from {L} where l_orderkey < {a.orders // 6}")
    ice.run(f"alter table c.{s}.small set ('write.target-file-size-bytes' = '{512 << 20}')")
print("files: " + str(ice.run("select (select count(*) from c.{0}.lineitem.files), (select count(*) from c.{0}.orders.files), (select count(*) from c.{0}.small.files), (select sum(file_size_in_bytes) // 1000000 from c.{0}.lineitem.files), (select sum(file_size_in_bytes) // 1000000 from c.{0}.small.files)".format(f"up_{ENGINES[0].name}"))) + " (lineitem, orders, small, MB of lineitem and of small)", flush=True)
print(f"{'':32}" + "".join(f"{e.name:>10} s  MB in MB out  gets  puts  gone peak GB" for e in ENGINES), flush=True)
for what, sql in [x for x in STEPS if re.search(a.steps, x[0])]:
    line = f"{what:32}"
    for e in ENGINES:
        q = sql.get(e.name, sql.get("")) if isinstance(sql, dict) else sql
        if q is None: line += f"{'none':>12}" + " " * 40; continue
        os.sync(); store("reset"); old = files(e.name); peak, t = 0, time.time()
        try:
            for one in q if isinstance(q, list) else [q]: e.run(text(one, e)); peak = max(peak, e.peak)
            took = time.time() - t
        except Exception as x: line += f"{'failed':>12}   " + str(x).replace("\n", " ")[:300]; continue
        c = store("stats") or {"received": sum(n for f, n in files(e.name).items() if f not in old)}
        now = files(e.name)
        line += f"{took:12.2f} {f"{c['bytes']/1e6:.0f}" if 'bytes' in c else '-':>6} {c.get('received', 0)/1e6:6.1f} {c['gets'] + c['heads'] if a.store else '-':>5} {c['writes'] if a.store else '-':>5} {'-' if a.store else sum(f not in now for f in old):>5} {peak:7.1f}"
    print(line, flush=True)
for t, x in (("lineitem", "sum(l_orderkey), sum(l_quantity), sum(l_tax), sum(l_discount), sum(hash(l_orderkey, l_linenumber, l_quantity, l_comment))"), ("orders", "sum(o_totalprice), sum(hash(o_orderkey, o_totalprice, o_comment))"), ("small", "sum(hash(l_orderkey, l_linenumber, l_comment))")):
    got = {e.name: judge.run(f"select count(*), {x} from c.up_{e.name}.{t}") for e in ENGINES}
    print(t, "same" if len({str(v) for v in got.values()}) == 1 else f"DIFFERENT {got}")
if len(ENGINES) and ENGINES[-1].name == "spark": ENGINES[-1].s.stop()
shutil.rmtree(W)
