"""wide_footers.py NAME=BIN..: a cold filter and sum over 4 files of 152 columns in 60 row groups, whose footers are 1.1 MB with 0.7 MB of page
indexes before them. A first read that falls short of either costs a round trip before the scan can ask for data. Prints time, requests and
bytes: medians of N runs in random order, by default 9. Makes the table on first use, in 25 s. Start the store with up.sh first; NET sets its
delays. W is the number of workers, by default 4. Needs pyiceberg."""
from concurrent.futures import ProcessPoolExecutor
from place import DATA, HERE, TESTS
import json, os, random, shutil, statistics, subprocess, sys, time
import urllib.request as U

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

COLUMNS, GROUPS, ROWS, LAKE = 150, 60, 40_000, f"{TESTS}/widefoot"
SQL = """SELECT date_trunc('day', ts) d, sum(amount) s, count(*) n FROM wide
WHERE ts >= timestamptz '2025-01-01 05:00:00+00' AND ts < timestamptz '2025-07-14 07:00:00+00' AND c1 <> 3 GROUP BY 1 ORDER BY 1"""


def write(i):
    con, out = duckdb.connect(), None
    con.execute("SET threads = 1; SET TimeZone = 'UTC'")
    cols = ", ".join(f"((r * {k * 2 + 3} + {i}) % {[7, 100, 3000, 5][k % 4]})::{['INT', 'BIGINT', 'VARCHAR', 'DOUBLE'][k % 4]} AS c{k}" for k in range(COLUMNS))
    for g in range(GROUPS):
        t = con.sql(f"SELECT timestamptz '2025-01-01' + to_seconds(({i * GROUPS * ROWS} + r) * 2) AS ts, ((r // 50) % 12)::DECIMAL(12, 2) AS amount, {cols} FROM range({g * ROWS}, {(g + 1) * ROWS}) t(r)").to_arrow_table()
        t = t.cast(pa.schema([pa.field(f.name, pa.timestamp("us", "UTC") if pa.types.is_timestamp(f.type) else f.type) for f in t.schema]))
        out = out or pq.ParquetWriter(f"{LAKE}/wide/data/f{i}.parquet", t.schema, compression="zstd", write_page_index=True, data_page_size=65536)
        out.write_table(t, row_group_size=ROWS)
    out.close()
    return t.schema


def make():
    from pyiceberg.catalog.sql import SqlCatalog
    shutil.rmtree(LAKE, ignore_errors=True)
    os.makedirs(f"{LAKE}/wide/data")
    with ProcessPoolExecutor(4) as pool:
        schema = list(pool.map(write, range(4)))[0]
    cat = SqlCatalog("x", uri=f"sqlite:///{LAKE}/cat.db", warehouse=f"file://{LAKE}")
    cat.create_namespace("m")
    table = cat.create_table("m.wide", schema=schema, location=f"file://{LAKE}/wide")
    table.add_files([f"file://{LAKE}/wide/data/f{i}.parquet" for i in range(4)])
    meta = table.metadata_location.removeprefix("file://")
    shutil.copy(meta, f"{os.path.dirname(meta)}/v1.metadata.json")
    open(f"{os.path.dirname(meta)}/version-hint.text", "w").write("1")
    os.remove(f"{LAKE}/cat.db")
    subprocess.run([sys.executable, f"{HERE}/to_store.py", LAKE, f"{DATA}widefoot", "s3://widefoot"], check=True, stdout=subprocess.DEVNULL)


def sim(path, post=False):
    return U.build_opener(U.ProxyHandler({})).open(U.Request(f"http://127.0.0.1:9110/_sim/{path}", data=b"" if post else None)).read()


if __name__ == "__main__":
    if not os.path.exists(f"{DATA}widefoot"):
        make()
    builds = [x.split("=") for x in sys.argv[1:]]
    got, answers = {name: [] for name, _ in builds}, set()
    for _ in range(int(os.environ.get("N", 9))):
        for name, binary in random.sample(builds, len(builds)):
            sim("reset", True)
            start = time.time()
            r = subprocess.run([f"{HERE}/ib.sh", binary, "widefoot", "--no-init", "--workers", os.environ.get("W", "4"), SQL], capture_output=True, text=True, check=True)
            took, stats = time.time() - start, json.loads(sim("stats"))
            answers.add("".join(l for l in r.stdout.splitlines() if "time_us" not in l))
            got[name].append((took * 1e3, stats["gets"], stats["bytes"] / 1e6))
    for name, runs in got.items():
        print(name, "{:.0f} ms, {:.0f} requests, {:.1f} MB".format(*(statistics.median(x[i] for x in runs) for i in range(3))))
    if len(answers) != 1:
        sys.exit("ANSWERS DIFFER")
