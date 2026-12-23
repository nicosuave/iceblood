"""TPC-H or TPC-DS tables written by iceblood in three ways: how long that takes, how large they get, and
how fast the queries are on each.

    encodings_speed.py ICEBLOOD PARQUET_DIR [RUNS]

PARQUET_DIR has one file a table, as `tpchgen-cli parquet -s 1 -o PARQUET_DIR` makes them for TPC-H,
and COPY from DuckDB's `dsdgen` for TPC-DS. The three are
  zstd     a dictionary or plain values, and zstd for everything
  chosen   an encoding and a codec for each column chunk, as iceblood picks them
  none     as chosen, without a codec
Queries are timed as whole runs of the program, the ways taking turns, and the best of RUNS counts.
Their text comes from DuckDB's extensions (PyPI: duckdb-core-ext-tpch and -tpcds). Needs duckdb,
pyarrow and pyiceberg.
"""
import collections
import glob
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import duckdb
import pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog

ICE, SOURCE = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
RUNS = int(sys.argv[3]) if len(sys.argv) > 3 else 5
WAYS = {
    "zstd": "with ('write.parquet.compression-codec' = 'zstd', 'iceblood.parquet.delta-encodings' = 'false')",
    "chosen": "",
    "none": "with ('write.parquet.compression-codec' = 'none')",
}


def run(home, sql):
    start = time.perf_counter()
    p = subprocess.run([ICE, "--warehouse", home, sql], capture_output=True, text=True)
    if p.returncode:
        sys.exit(f"{sql[:300]}\n{p.stderr}")
    return p.stdout, time.perf_counter() - start


def rows_of(answer):
    """The rows, with fractions to 9 digits: a sum of doubles depends on the order of its parts."""
    lines = [x for x in answer.splitlines() if "time_us" not in x]
    return [re.sub(r"-?\d+\.\d+(e[+-]?\d+)?", lambda m: f"{float(m[0]):.9g}", x) for x in lines]


def sql_type(t):
    names = {"int32": "int", "int64": "bigint", "date32[day]": "date", "string": "varchar", "string_view": "varchar", "large_string": "varchar"}
    return names.get(str(t)) or f"decimal({t.precision},{t.scale})"


work = tempfile.mkdtemp(prefix="iceblood-ways-")
catalog = SqlCatalog("x", uri=f"sqlite:///{work}/x.db", warehouse=f"file://{work}")
catalog.create_namespace("m")
tables = {}
for path in sorted(glob.glob(f"{SOURCE}/*.parquet")):
    name = os.path.basename(path)[:-8]
    schema = pq.read_schema(path)
    made = catalog.create_table(f"m.{name}", schema, location=f"file://{work}/src/{name}")
    os.makedirs(f"{work}/src/{name}/data")
    os.link(path, f"{work}/src/{name}/data/a.parquet") if os.stat(path).st_dev == os.stat(work).st_dev else shutil.copy(path, f"{work}/src/{name}/data/a.parquet")
    made.add_files([f"file://{work}/src/{name}/data/a.parquet"])
    now = catalog.load_table(f"m.{name}").metadata_location.replace("file://", "")
    shutil.copy(now, f"{work}/src/{name}/metadata/v1.metadata.json")
    with open(f"{work}/src/{name}/metadata/version-hint.text", "w") as f:
        f.write("1")
    tables[name] = ", ".join(f"{c.name} {sql_type(c.type)}" for c in schema)

for way, props in WAYS.items():
    os.makedirs(f"{work}/{way}")
    took = 0
    for name, columns in tables.items():
        os.symlink(f"{work}/src/{name}", f"{work}/{way}/src_{name}")
        run(f"{work}/{way}", f"create table {name} ({columns}) {props}")
        took += run(f"{work}/{way}", f"insert into {name} select * from src_{name}")[1]
    used, size = collections.Counter(), 0
    for f in glob.glob(f"{work}/{way}/*/data/**/*.parquet", recursive=True):
        if "/src_" in f:
            continue
        size += os.path.getsize(f)
        m = pq.ParquetFile(f).metadata
        for g in range(m.num_row_groups):
            for j in range(m.num_columns):
                c = m.row_group(g).column(j)
                kind = [e for e in c.encodings if e not in ("PLAIN", "RLE")] or ["PLAIN"]
                used[f"{kind[0]} {c.compression}"] += c.total_compressed_size
    print(f"{way}: {size / 1e6:.1f} MB, written in {took:.1f} s; MB by encoding", {k: round(v / 1e6, 1) for k, v in used.most_common()}, flush=True)

db = duckdb.connect()
db.execute(f"set extension_directory = '{glob.glob(sys.prefix + '/lib/python3*/site-packages/.duckdb_extensions')[0]}'")
suite = "tpcds" if "store_sales" in tables else "tpch"
db.execute(f"load {suite}")
total, ratio = collections.Counter(), collections.Counter()
queries = db.execute(f"from {suite}_queries()").fetchall()
for number, sql in queries:
    best, answers = {}, {}
    for _ in range(RUNS):
        for way in WAYS:
            answers[way], took = run(f"{work}/{way}", sql)
            best[way] = min(best.get(way, 1e9), took)
    rows = {way: rows_of(a) for way, a in answers.items()}
    if any(r != rows["zstd"] for r in rows.values()):
        sys.exit(f"Q{number} gives different answers: {[x for x in zip(*rows.values()) if len(set(x)) > 1][:2]}")
    for way in WAYS:
        total[way] += best[way]
        ratio[way] += math.log(best[way] / best["zstd"]) / len(queries)
    print(f"Q{number:02d}", " ".join(f"{way} {best[way] * 1000:6.0f} ms" for way in WAYS), flush=True)
for way in WAYS:
    print(f"{way}: {total[way]:.2f} s in all, {math.exp(ratio[way]):.3f} of zstd's time in the geometric mean")
shutil.rmtree(work)
