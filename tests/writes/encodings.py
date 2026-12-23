"""Random columns written by iceblood, read back with PyArrow, DuckDB and iceblood itself.

    encodings.py ICEBLOOD [SEED [ROUNDS]]

Columns are made to suit each encoding: steps, small ranges, few values, noise, extremes, and nulls in
runs and at random. Every value must come back, and the encodings that were used are counted at the end.
Needs duckdb, pyarrow, numpy and pyiceberg.
"""
import collections
import datetime
import decimal
import glob
import os
import shutil
import subprocess
import sys
import tempfile

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog

ICE = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 6
TYPES = {
    "int": pa.int32(),
    "bigint": pa.int64(),
    "date": pa.date32(),
    "timestamp": pa.timestamp("us"),
    "decimal(9,2)": pa.decimal128(9, 2),
    "decimal(18,3)": pa.decimal128(18, 3),
    "decimal(30,4)": pa.decimal128(30, 4),
    "double": pa.float64(),
    "boolean": pa.bool_(),
    "varchar": pa.string(),
    "blob": pa.binary(),
}
# The whole numbers that each type holds.
MOST = {"int": 2**31 - 1, "bigint": 2**63 - 1, "date": 60_000, "timestamp": 4 * 10**15, "decimal(9,2)": 10**9 - 1, "decimal(18,3)": 10**18 - 1, "decimal(30,4)": 2**62, "double": 2**50}


def numbers(r, n, most):
    kind = r.integers(8)
    if kind == 0:  # steps of one, as an id
        return r.integers(0, max(1, most - n) if most > n else 1) + np.arange(n, dtype=np.int64) % most
    if kind == 1:  # steps of random size, as times of events
        return np.minimum(np.cumsum(r.integers(0, max(2, min(most // (n + 1), 5000)), n)), most)
    if kind == 2:  # a small range far from zero
        low = r.integers(-most // 2, most // 2)
        return low + r.integers(0, min(1000, most // 4), n)
    if kind == 3:  # few values
        return r.choice(r.integers(-most, most, int(r.integers(1, 300))), n)
    if kind == 4:  # any value
        return r.integers(-most, most, n)
    if kind == 5:  # both ends, so that differences wrap
        return np.where(r.random(n) < 0.5, -most, most)
    if kind == 6:  # one value
        return np.full(n, r.integers(-most, most))
    return np.sort(r.integers(-most, most, n))[::-1].copy()


def texts(r, n):
    kind = r.integers(5)
    if kind == 0:
        return [f"name {i}" for i in r.integers(0, 200, n)]
    if kind == 1:
        return [f"row {i:09d}" for i in range(n)]
    if kind == 2:
        return [bytes(r.integers(33, 127, k, dtype=np.uint8)).decode() for k in r.integers(0, 40, n)]
    if kind == 3:
        return ["é" * int(k) for k in r.integers(0, 9, n)]
    words = "carefully final deposits sleep furiously across the ironic packages".split()
    return [" ".join(r.choice(words, k)) for k in r.integers(1, 9, n)]


def column(r, n, name):
    t = TYPES[name]
    if name in ("varchar", "blob"):
        col = pa.array(texts(r, n), pa.string())
        col = col.cast(t)
    elif name == "boolean":
        col = pa.array(r.random(n) < r.random())
    elif name == "double":
        col = pa.array(numbers(r, n, MOST[name]) / 8.0)
    elif name.startswith("decimal"):
        scale = t.scale
        with decimal.localcontext(prec=50):
            col = pa.array([decimal.Decimal(int(v)).scaleb(-scale) for v in numbers(r, n, MOST[name])], t)
    else:
        wide = pa.array(numbers(r, n, MOST[name]))
        col = (wide.cast(pa.int32()) if name in ("int", "date") else wide).cast(t)
    how = r.integers(4)
    if how == 0:
        return col
    if how == 1:
        gone = r.random(n) < r.random()
    elif how == 2:  # long runs without a value, whole pages among them
        gone = np.arange(n) // int(r.integers(1, 40_000)) % 2 == r.integers(2)
    else:
        gone = np.full(n, r.random() < 0.3)
    return pc.if_else(pa.array(gone), pa.scalar(None, t), col)


def run(home, sql):
    p = subprocess.run([ICE, "--warehouse", home, sql], capture_output=True, text=True)
    if p.returncode:
        sys.exit(f"{sql[:300]}\n{p.stderr}")
    return p.stdout.splitlines()


def import_table(home, data):
    os.makedirs(f"{home}/src/data")
    pq.write_table(data, f"{home}/src/data/a.parquet")
    catalog = SqlCatalog("x", uri=f"sqlite:///{home}/x.db", warehouse=f"file://{home}")
    catalog.create_namespace("m")
    made = catalog.create_table("m.src", data.schema, location=f"file://{home}/src")
    made.add_files([f"file://{home}/src/data/a.parquet"])
    now = catalog.load_table("m.src").metadata_location.replace("file://", "")
    shutil.copy(now, f"{home}/src/metadata/v1.metadata.json")
    with open(f"{home}/src/metadata/version-hint.text", "w") as f:
        f.write("1")


used = collections.Counter()
for seed in range(SEED, SEED + ROUNDS):
    r = np.random.default_rng(seed)
    n = int(r.choice([1, 7, 129, 5000, 20_000, 70_000, 300_000]))
    names = [str(x) for x in r.choice(list(TYPES), 10)]
    data = pa.table({"k": pa.array(np.arange(n))} | {f"c{i}": column(r, n, t) for i, t in enumerate(names)})
    home = tempfile.mkdtemp(prefix="iceblood-encodings-")
    import_table(home, data)
    columns = ", ".join(["k bigint"] + [f"c{i} {t}" for i, t in enumerate(names)])
    want = data.sort_by("k")
    for label, props in {
        "chosen": "",
        "gzip": "with ('write.parquet.compression-codec' = 'gzip')",
        "plain": "with ('write.parquet.compression-codec' = 'none', 'iceblood.parquet.delta-encodings' = 'false')",
    }.items():
        run(home, f"create table {label} ({columns}) {props}")
        run(home, f"insert into {label} select * from src")
        files = sorted(glob.glob(f"{home}/{label}/data/**/*.parquet", recursive=True))
        got = pa.concat_tables([pq.ParquetFile(f).read().cast(data.schema) for f in files]).sort_by("k")
        db = duckdb.connect()
        duck = db.execute("select * from read_parquet($1) order by k", [files]).to_arrow_table().cast(data.schema)
        for reader, back in (("PyArrow", got), ("DuckDB", duck)):
            for c in want.column_names:
                if not back[c].combine_chunks().equals(want[c].combine_chunks()):
                    sys.exit(f"seed {seed}, {label}: {reader} reads other values in {c} {dict(zip(['c%d' % i for i in range(10)], names))[c]}")
        same = " and ".join(f"a.c{i} is not distinct from b.c{i}" for i in range(10))
        ours = run(home, f"select count(*) from src a join {label} b on a.k = b.k where {same}")
        if ours[1] != str(n):
            sys.exit(f"seed {seed}, {label}: iceblood finds {ours[1]} of {n} rows the same")
        for f in files:
            m = pq.ParquetFile(f).metadata
            for g in range(m.num_row_groups):
                for j in range(m.num_columns):
                    c = m.row_group(g).column(j)
                    kinds = [e for e in c.encodings if e not in ("PLAIN", "RLE")] or ["PLAIN"]
                    if label == "chosen":
                        used[f"{kinds[0]} {c.compression}"] += 1
                    elif label == "plain" and (c.compression != "UNCOMPRESSED" or "DELTA" in kinds[0]):
                        sys.exit(f"seed {seed}: {kinds[0]} {c.compression} was asked not to be used")
    shutil.rmtree(home)
    print(f"seed {seed}: {n} rows, the same in all readers", flush=True)
print("chunks:", dict(used))
