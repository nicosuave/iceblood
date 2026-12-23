"""Bytes read, time and answers of iceblood and DuckDB for filters and aggregates that could skip files. See README.md."""
import argparse
import datetime as dt
import glob
import math
import os
import re
import subprocess
import sys
import tempfile
import time

import duckdb
import pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.transforms import DayTransform, TruncateTransform
from pyiceberg.types import IntegerType, LongType, NestedField, TimestampType

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = 20
STEP = 1 << 40
COLUMNS = "(d INTEGER, x BIGINT NOT NULL, y BIGINT, ts TIMESTAMP, s VARCHAR, flag BOOLEAN, g INTEGER, z BIGINT, n BIGINT)"
LEAST, MOST = -(2**31), 2**31 - 1


def source(rows):
    """Columns that hardly compress, so that bytes tell what was read. Each file has its own range of x and day of ts."""
    f = f"(i // {rows // FILES})"
    return f"""SELECT {f}::INT d, {f} * {STEP} + (hash(i) % {STEP})::BIGINT x, (hash(i + 99999999) >> 2)::BIGINT y,
        TIMESTAMP '2026-01-01' + to_days({f}::INT) + to_microseconds((hash(i * 3) % 86400000000)::BIGINT) ts,
        md5(i::VARCHAR) s, i < {rows} * 9 // 40 flag, (hash(i * 7) % 1000)::INT g,
        {f} * {STEP} + (hash(i * 11) % {STEP})::BIGINT - 3 * {STEP} z,
        CASE WHEN i >= {rows} // 2 THEN (hash(i * 5) >> 2)::BIGINT END n FROM range({rows}) t(i)"""


def ask(binary, folder, sql, stats=False):
    args = [binary, "--no-init", "--folder", folder] + (["--stats"] if stats else []) + [sql]
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{sql}\n{r.stdout}{r.stderr}")
    return r.stdout, r.stdout + r.stderr


def ours(binary, folder, sql):
    out, told = ask(binary, folder, sql, True)
    seen = {k: 0 for k in ("files", "bytes_read")}
    for line in re.findall(r"ScanStats (.*)", told):
        for k in seen:
            seen[k] += sum(int(v) for v in re.findall(rf"\b{k}: (\d+)", line))
    ms = re.search(r"time_us=(\d+)", told)
    rows = [l for l in out.splitlines()[1:] if "ScanStats" not in l and not l.startswith("time_us")]
    return rows, seen["files"], seen["bytes_read"] / 1e6, int(ms[1]) / 1e3 if ms else math.nan


def connect():
    found = glob.glob(sys.prefix + "/lib/python3*/site-packages/.duckdb_extensions")
    con = duckdb.connect(config={"threads": os.cpu_count() or 4, **({"extension_directory": found[0]} if found else {})})
    con.execute("LOAD avro; LOAD iceberg; SET enable_external_file_cache = false; SET unsafe_enable_version_guessing = true")
    return con


def theirs(folder, sql):
    con = connect()
    for t in ("r", "small"):
        con.execute(f"CREATE VIEW {t} AS FROM iceberg_scan('{folder}/{t}')")
    con.execute("CALL enable_logging('FileSystem')")
    start = time.time()
    rows = con.execute(sql).fetchall()
    ms = (time.time() - start) * 1e3
    con.execute("CALL disable_logging()")
    files, size = con.execute("""SELECT count(DISTINCT path), coalesce(sum(bytes), 0) FROM duckdb_logs_parsed('FileSystem')
        WHERE op = 'READ' AND path LIKE '%.parquet'""").fetchone()
    return rows, files, float(size) / 1e6, ms


def text(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, dt.datetime):
        return v.isoformat(" ").rstrip("0").rstrip(".") if v.microsecond else v.isoformat(" ")
    return str(v)


def compare(binary, folder, rows):
    con = duckdb.connect()
    con.execute(f"COPY ({source(rows)}) TO '{folder}/source.parquet'")
    ask(binary, folder, f"CREATE TABLE r {COLUMNS} PARTITIONED BY (d)")
    ask(binary, folder, f"INSERT INTO r SELECT * FROM '{folder}/source.parquet'")
    ask(binary, folder, "CREATE TABLE small AS SELECT unnest([1, 2, 3, 7])::INTEGER g")
    wrong = 0
    print(f"{'iceblood: files':>15} {'MB':>7} {'ms':>6} {'DuckDB: files':>14} {'MB':>7} {'ms':>6}")
    for sql in open(f"{HERE}/queries.sql").read().splitlines():
        a, b = ours(binary, folder, sql), theirs(folder, sql)
        same = sorted(a[0]) == sorted(",".join(text(v) for v in row) for row in b[0])
        wrong += not same
        print(f"{a[1]:>15} {a[2]:>7.1f} {a[3]:>6.0f} {b[1]:>14} {b[2]:>7.1f} {b[3]:>6.0f}  {sql}{'' if same else '  DIFFERENT ANSWERS'}")
    return wrong


def make(cat, folder, name, typ, transform, column, props):
    t = cat.create_table(f"d.{name}", Schema(NestedField(1, "k", typ, required=False)), location=f"file://{folder}/{name}",
                         partition_spec=PartitionSpec(PartitionField(1, 1000, transform, "p")), properties=props)
    t.append(pa.table({"k": column}))


def partitions(binary, folder):
    """Filters on tables that only partition values can prune, with integers whose partition value wraps round."""
    cat = SqlCatalog("x", uri=f"sqlite:///{folder}/catalog.db", warehouse=f"file://{folder}")
    cat.create_namespace("d")
    bare = {"write.metadata.metrics.default": "none"}
    ints = [LEAST, LEAST + 1, LEAST + 9, -11, -10, -5, 0, 5, 10, MOST - 9, MOST - 1, MOST]
    days = [dt.datetime(2026, 1, 1) + dt.timedelta(hours=6 * i) for i in range(40)]
    wrong = 0
    for width in (7, 8, 10, 2**30, 2**31 - 1):
        for typ, kind in ((IntegerType(), pa.int32()), (LongType(), pa.int64())):
            for props in ({}, bare):
                name = f"t{width}_{kind}_{len(props)}"
                values = ints + ([-(2**63), -(2**63) + 1, 2**63 - 1] if kind == pa.int64() else [])
                try:
                    make(cat, folder, name, typ, TruncateTransform(width), pa.array(values, kind), props)
                except OverflowError:  # PyIceberg can't write a partition value past 64 bits
                    values = ints
                    name += "_"
                    make(cat, folder, name, typ, TruncateTransform(width), pa.array(values, kind), props)
                ask(binary, folder, f"CREATE TABLE own_{name} (k {'INTEGER' if kind == pa.int32() else 'BIGINT'}) PARTITIONED BY (truncate({width}, k))")
                ask(binary, folder, f"INSERT INTO own_{name} VALUES {', '.join(f'({v})' for v in values)}")
                for table in (name, f"own_{name}"):
                    for c in values:
                        for op, true in (("=", lambda v: v == c), ("<", lambda v: v < c), ("<=", lambda v: v <= c), (">", lambda v: v > c), (">=", lambda v: v >= c)):
                            wrong += check(binary, folder, f"SELECT count(*) FROM {table} WHERE k {op} {c}", sum(map(true, values)))
    make(cat, folder, "by_day", TimestampType(), DayTransform(), pa.array(days, pa.timestamp("us")), bare)
    for op, true in (("<", lambda v: v < days[12]), ("<=", lambda v: v <= days[12]), (">", lambda v: v > days[12]), (">=", lambda v: v >= days[12])):
        wrong += check(binary, folder, f"SELECT count(*) FROM by_day WHERE k {op} TIMESTAMP '{days[12]}'", sum(map(true, days)), files=math.ceil(sum(map(true, days)) / 4))
    return wrong


def check(binary, folder, sql, want, files=None):
    rows, read, _, _ = ours(binary, folder, sql)
    if rows == [str(want)] and (files is None or read == files):
        return 0
    print(f"{sql}: {rows} from {read} files, not {want}{'' if files is None else f' from {files}'}")
    return 1


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("--rows", type=int, default=4_000_000)
    p.add_argument("--only", choices=["queries", "partitions"])
    a = p.parse_args()
    binary = os.path.abspath(a.binary)
    wrong = 0
    with tempfile.TemporaryDirectory() as folder:
        if a.only != "partitions":
            wrong += compare(binary, folder, a.rows)
        if a.only != "queries":
            wrong += partitions(binary, folder)
    print(f"{wrong} wrong")
    sys.exit(wrong > 0)


main()
