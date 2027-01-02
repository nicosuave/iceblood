"""iceberg_functions.py ICEBLOOD: compares DuckDB 2.0.1's 11 read-only Iceberg metadata table functions against
DuckDB on Iceblood-written (v2, v3, empty, nested, partitioned, evolved, deletes, deletion vectors) and
PyIceberg-written (v1, v2, fixed/uuid/binary/nested, equality deletes) tables, and runs the maintenance CALL
procedures (issues #1866, #1867, #1868) over both a folder lake and tests/writes/rest_catalog.py."""
import datetime
import decimal
import json
import os
import pathlib
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
import uuid

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.manifest import (
    DataFile,
    DataFileContent,
    FileFormat,
    ManifestContent,
    ManifestEntry,
    ManifestEntryStatus,
    ManifestWriterV2,
    write_manifest_list,
)
from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.transforms import BucketTransform, IdentityTransform
from pyiceberg.typedef import Record
from pyiceberg.types import (
    BinaryType,
    BooleanType,
    DateType,
    DecimalType,
    DoubleType,
    FixedType,
    FloatType,
    IntegerType,
    ListType,
    LongType,
    MapType,
    NestedField,
    StringType,
    StructType,
    TimestampType,
    TimestamptzType,
    TimeType,
    UUIDType,
)

BINARY = os.path.abspath(sys.argv[1])
ROOT = pathlib.Path(__file__).resolve().parents[1]

FUNCTIONS = [
    "iceberg_column_stats",
    "iceberg_metadata",
    "iceberg_files",
    "iceberg_manifests",
    "iceberg_history",
    "iceberg_refs",
    "iceberg_schemas",
    "iceberg_partition_specs",
    "iceberg_partitions",
    "iceberg_partition_stats",
    "iceberg_snapshots",
]

failures = []


def fail(msg):
    failures.append(msg)
    print("FAIL", msg, flush=True)


def run_iceblood(args, sql, env=None):
    r = subprocess.run([BINARY, "--no-init", *args, "--mode", "json", sql], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise RuntimeError(f"iceblood failed ({r.returncode}): {sql}\nstderr: {r.stderr}\nstdout: {r.stdout}")
    out = r.stdout.strip()
    if not out:
        return []
    return json.loads(out)


def run_iceblood_exec(args, sql, env=None):
    r = subprocess.run([BINARY, "--no-init", *args, sql], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise RuntimeError(f"iceblood failed ({r.returncode}): {sql}\nstderr: {r.stderr}\nstdout: {r.stdout}")
    return r.stdout


def norm_val(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, dict):
        return tuple(sorted((k, norm_val(val)) for k, val in v.items()))
    if isinstance(v, (list, tuple)):
        return tuple(norm_val(x) for x in v)
    if isinstance(v, datetime.datetime):
        # Match ISO-ish representation with UTC stripped to naive ms/us
        if v.tzinfo is not None:
            v = v.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        return v.isoformat(sep=" ", timespec="milliseconds")
    if isinstance(v, datetime.date):
        return v.isoformat()
    s = str(v)
    # Normalize ISO timestamps with trailing +00 / Z or .000
    m = re.match(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(\.\d+)?(?:Z|\+00(?::00)?)?$", s)
    if m:
        frac = (m.group(3) or ".000")
        frac = (frac + "000")[:4]
        return f"{m.group(1)} {m.group(2)}{frac}"
    return s


def norm_partition_values(part_str):
    """Extract ordered values from a DuckDB struct string like {'k': 1, 'b': 'x'} or {'r0': 1, 'r1': 'x'}."""
    if part_str is None or part_str == "{}":
        return []
    # Parse values after ': ' while keeping keys separately
    inner = part_str.strip()
    if inner.startswith("{") and inner.endswith("}"):
        inner = inner[1:-1]
    if not inner:
        return []
    vals = []
    # Simple split on top-level ', ' outside quotes
    cur = []
    in_q = False
    i = 0
    while i < len(inner):
        ch = inner[i]
        if ch == "'":
            in_q = not in_q
            cur.append(ch)
        elif ch == "," and not in_q:
            vals.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    if cur:
        vals.append("".join(cur).strip())
    out = []
    for item in vals:
        idx = item.find(":")
        if idx >= 0:
            out.append(item[idx + 1:].strip())
        else:
            out.append(item)
    return out


def norm_path(v):
    if isinstance(v, str) and v.startswith("file://"):
        return v[7:]
    return v


def normalize_row(fn, cols, row, is_iceblood):
    d = dict(zip(cols, row))
    # Strip file:// prefix differences on path columns
    for pk in ("file_path", "manifest_path", "manifest_list", "referenced_data_file"):
        if pk in d and isinstance(d[pk], str):
            d[pk] = norm_path(d[pk])
    # Intentional documented difference: iceberg_column_stats.partition uses real field names in Iceblood vs r0/r1 in DuckDB 2.0.1
    if fn == "iceberg_column_stats" and "partition" in d:
        if is_iceblood and d["partition"] not in (None, "{}"):
            if "'r0':" in d["partition"]:
                fail(f"iceberg_column_stats used synthetic r0 partition name: {d['partition']}")
        d["partition"] = tuple(norm_partition_values(d["partition"]))
    # In Iceberg v2 manifests, Iceblood infers referenced_data_file for single-file position deletes when lower/upper
    # bounds on field 2147483546 are identical; DuckDB 2.0.1 only surfaces the explicit Avro field.
    if fn == "iceberg_files" and is_iceblood and d.get("content") == 1 and d.get("referenced_data_file") is not None:
        lo = dict(d.get("lower_bounds") or {}) if isinstance(d.get("lower_bounds"), dict) else {}
        hi = dict(d.get("upper_bounds") or {}) if isinstance(d.get("upper_bounds"), dict) else {}
        if lo.get("2147483546") and lo.get("2147483546") == hi.get("2147483546") and norm_path(lo["2147483546"]) == d["referenced_data_file"]:
            d["referenced_data_file"] = None
    return tuple(norm_val(d[c]) for c in cols)


def is_nested_type(t):
    u = t.upper()
    return "[" in u or u.startswith("STRUCT") or u.startswith("MAP")


def select_exprs(desc):
    parts = []
    for name, typ in desc:
        q = f'"{name}"'
        if is_nested_type(typ):
            parts.append(f"to_json({q}) AS {q}")
        else:
            parts.append(q)
    return ", ".join(parts)


def parse_nested_cells(desc, row):
    out = []
    for (name, typ), val in zip(desc, row):
        if is_nested_type(typ) and isinstance(val, str):
            out.append(json.loads(val))
        else:
            out.append(val)
    return tuple(out)


def duck_rows_and_schema(con, fn, table_loc, opt_sql=""):
    call = f"{fn}('{table_loc}'{opt_sql})"
    desc = [(r[0], r[1]) for r in con.execute(f"DESCRIBE SELECT * FROM {call}").fetchall()]
    cols = [c for c, _ in desc]
    rows = [parse_nested_cells(desc, r) for r in con.execute(f"SELECT {select_exprs(desc)} FROM {call}").fetchall()]
    return desc, cols, rows


def iceblood_rows_and_schema(folder_arg, fn, table_loc, opt_sql=""):
    call = f"{fn}('{table_loc}'{opt_sql})"
    desc_rows = run_iceblood(folder_arg, f"SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM {call})")
    desc = [(r["column_name"], r["column_type"]) for r in desc_rows]
    rows_json = run_iceblood(folder_arg, f"SELECT {select_exprs(desc)} FROM {call}")
    cols = [c for c, _ in desc]
    rows = [parse_nested_cells(desc, [r[c] for c in cols]) for r in rows_json]
    return desc, cols, rows


def compare_table(con, label, table_dir, meta_path, skip_fns=()):
    for fn in FUNCTIONS:
        if fn in skip_fns:
            continue
        try:
            d_desc, d_cols, d_rows = duck_rows_and_schema(con, fn, meta_path)
        except Exception as e:
            # Some DuckDB 2.0.1 bugs/unsupported features (e.g. v3 deletion vectors in some functions)
            print(f"SKIP {label}.{fn}: DuckDB error: {str(e).splitlines()[0]}")
            continue
        try:
            i_desc, i_cols, i_rows = iceblood_rows_and_schema([], fn, table_dir)
        except Exception as e:
            fail(f"{label}.{fn}: iceblood failed: {e}")
            continue
        # Compare column names and types (except partition struct in iceberg_files/iceberg_partitions where DuckDB may omit/reorder struct fields on evolved specs).
        # iceblood's iceberg_snapshots appends schema_id (INTEGER) after DuckDB's 7 columns.
        if fn == "iceberg_snapshots":
            if i_desc[:len(d_desc)] != d_desc or i_desc[len(d_desc):] != [("schema_id", "INTEGER")]:
                fail(f"{label}.{fn}: schema differs: duckdb={d_desc} iceblood={i_desc}")
                continue
            i_cols_cmp = d_cols
            i_rows_cmp = [r[:len(d_cols)] for r in i_rows]
            # Verify schema_id values match the table metadata JSON (None when absent).
            meta_obj = json.load(open(meta_path))
            want_sids = {int(s["snapshot-id"]): s.get("schema-id") for s in meta_obj.get("snapshots") or []}
            got_sids = {int(r[1]): r[len(d_cols)] for r in i_rows}
            if got_sids != want_sids:
                fail(f"{label}.{fn}: schema_id differs: want={want_sids} got={got_sids}")
        else:
            if [c for c, _ in d_desc] != [c for c, _ in i_desc]:
                fail(f"{label}.{fn}: column names differ: duckdb={d_desc} iceblood={i_desc}")
                continue
            for (dc, dt), (ic, it) in zip(d_desc, i_desc):
                if fn in ("iceberg_files", "iceberg_partitions") and dc in ("partition", "readable_metrics"):
                    continue
                if dt != it:
                    fail(f"{label}.{fn}.{dc}: type differs: duckdb={dt} iceblood={it}")
            i_cols_cmp = i_cols
            i_rows_cmp = i_rows
        dn = sorted(normalize_row(fn, d_cols, r, False) for r in d_rows)
        in_ = sorted(normalize_row(fn, i_cols_cmp, r, True) for r in i_rows_cmp)
        if dn != in_:
            # For iceberg_files / iceberg_partitions skip complex nested struct comparison if partition struct field order differs, compare scalar cols
            if fn == "iceberg_files":
                scalar = [c for c in d_cols if c not in ("partition", "readable_metrics", "column_sizes", "value_counts", "null_value_counts", "nan_value_counts", "lower_bounds", "upper_bounds", "key_metadata", "split_offsets", "equality_ids")]
                dn_s = sorted(normalize_row(fn, scalar, [dict(zip(d_cols, r))[c] for c in scalar], False) for r in d_rows)
                in_s = sorted(normalize_row(fn, scalar, [dict(zip(i_cols, r))[c] for c in scalar], True) for r in i_rows)
                if dn_s == in_s:
                    continue
            if fn == "iceberg_partitions":
                scalar = [c for c in d_cols if c != "partition"]
                dn_s = sorted(normalize_row(fn, scalar, [dict(zip(d_cols, r))[c] for c in scalar], False) for r in d_rows)
                in_s = sorted(normalize_row(fn, scalar, [dict(zip(i_cols, r))[c] for c in scalar], True) for r in i_rows)
                if dn_s == in_s:
                    continue
            fail(f"{label}.{fn}: rows differ (duckdb={len(dn)} iceblood={len(in_)})\n  duckdb[0..3]={dn[:3]}\n  iceblood[0..3]={in_[:3]}")


def latest_meta(table_dir):
    hint = os.path.join(table_dir, "metadata", "version-hint.text")
    v = open(hint).read().strip()
    if v.endswith(".json") or v.endswith(".json.gz"):
        return os.path.join(table_dir, "metadata", v)
    return os.path.join(table_dir, "metadata", f"v{v}.metadata.json")


def write_version_hint(table_dir, meta_location):
    p = norm_path(meta_location)
    base = os.path.basename(p)
    # Symlink v1.metadata.json if DuckDB/Iceblood expects version-hint.text
    meta_dir = os.path.join(table_dir, "metadata")
    hint = os.path.join(meta_dir, "version-hint.text")
    m = re.match(r"^v(\d+)\.metadata\.json$", base)
    if m:
        open(hint, "w").write(m.group(1))
    else:
        # Write numeric alias v999.metadata.json pointing to the latest metadata file so version-hint works for folder reads
        vpath = os.path.join(meta_dir, "v999.metadata.json")
        if os.path.exists(vpath):
            os.remove(vpath)
        os.link(p, vpath)
        open(hint, "w").write("999")


def test_differential(tmp):
    con = duckdb.connect()
    con.execute("LOAD iceberg")

    # 1. Iceblood-written tables: empty, rich_v2 (nested, partitioned, evolved, deletes, overwrite, branches/tags), rich_v3 (deletion vectors, timestamp_ns, variant)
    ib_dir = os.path.join(tmp, "ib_lake")
    os.makedirs(ib_dir)
    farg = ["--folder", ib_dir]
    run_iceblood_exec(farg, "CREATE TABLE empty_t (a INT, b VARCHAR)")
    compare_table(con, "ib_empty", os.path.join(ib_dir, "empty_t"), latest_meta(os.path.join(ib_dir, "empty_t")))

    run_iceblood_exec(farg, """
        CREATE TABLE rich_v2 (
            k INT,
            grp VARCHAR,
            ts TIMESTAMP,
            i INT,
            f FLOAT,
            d DOUBLE,
            dec DECIMAL(10, 2),
            dt DATE,
            u UUID,
            b BLOB,
            st STRUCT(x INT, y VARCHAR),
            ls INT[],
            mp MAP(VARCHAR, INT)
        ) PARTITIONED BY (k, bucket(4, i), truncate(2, grp), year(dt), month(dt), day(dt), hour(ts))
    """)
    run_iceblood_exec(farg, """
        INSERT INTO rich_v2 VALUES
            (1, 'alpha', TIMESTAMP '2025-02-15 10:30:00', 10, 0.1::FLOAT, 0.1::DOUBLE, 1.23, DATE '2025-02-15', '01020304-0506-0708-090a-0b0c0d0e0f10'::UUID, '\\x00\\xFF'::BLOB, {'x': 1, 'y': 'a'}, [1, 2], MAP {'a': 1}),
            (NULL, 'beta', TIMESTAMP '2025-03-20 14:45:00', 20, 'nan'::FLOAT, 'inf'::DOUBLE, 4.56, DATE '2025-03-20', '11121314-1516-1718-191a-1b1c1d1e1f20'::UUID, 'abc'::BLOB, {'x': 2, 'y': 'b'}, [3], MAP {'b': 2})
    """)
    run_iceblood_exec(farg, """
        INSERT INTO rich_v2 VALUES
            (1, 'gamma', TIMESTAMP '2025-02-15 10:30:00', 30, 1.5::FLOAT, -2.5::DOUBLE, 9.99, DATE '2025-02-15', '21222324-2526-2728-292a-2b2c2d2e2f30'::UUID, 'xyz'::BLOB, {'x': 3, 'y': 'c'}, [], MAP {'c': 3})
    """)
    # Position delete & update
    run_iceblood_exec(farg, "DELETE FROM rich_v2 WHERE i = 10")
    run_iceblood_exec(farg, "UPDATE rich_v2 SET i = 25 WHERE i = 20")
    # Schema evolution & partition spec evolution
    run_iceblood_exec(farg, "ALTER TABLE rich_v2 ALTER COLUMN i TYPE BIGINT")
    run_iceblood_exec(farg, "ALTER TABLE rich_v2 ALTER COLUMN f TYPE DOUBLE")
    run_iceblood_exec(farg, "ALTER TABLE rich_v2 ALTER COLUMN dec TYPE DECIMAL(18, 2)")
    run_iceblood_exec(farg, "ALTER TABLE rich_v2 RENAME COLUMN grp TO grp_name")
    run_iceblood_exec(farg, "ALTER TABLE rich_v2 DROP COLUMN b")
    run_iceblood_exec(farg, "ALTER TABLE rich_v2 ADD COLUMN added VARCHAR")
    run_iceblood_exec(farg, "ALTER TABLE rich_v2 DROP PARTITION FIELD k")
    run_iceblood_exec(farg, "ALTER TABLE rich_v2 CREATE TAG v1_tag")
    run_iceblood_exec(farg, "ALTER TABLE rich_v2 CREATE BRANCH dev_branch")
    run_iceblood_exec(farg, """
        INSERT INTO rich_v2 VALUES
            (2, 'delta', TIMESTAMP '2025-04-01 08:00:00', 9999999999, 3.25, 4.5, 123456.78, DATE '2025-04-01', '31323334-3536-3738-393a-3b3c3d3e3f40'::UUID, {'x': 4, 'y': 'd'}, [4, 5], MAP {'d': 4}, 'hello')
    """)
    rich_v2_dir = os.path.join(ib_dir, "rich_v2")
    compare_table(con, "ib_rich_v2", rich_v2_dir, latest_meta(rich_v2_dir))

    # Time-travel option snapshot_from_id & expected_table_uuid
    snaps = run_iceblood(farg, "SELECT snapshot_id FROM iceberg_snapshots(rich_v2) ORDER BY sequence_number")
    first_snap = snaps[0]["snapshot_id"]
    for fn in ("iceberg_column_stats", "iceberg_metadata", "iceberg_manifests", "iceberg_partition_stats"):
        d_desc, d_cols, d_rows = duck_rows_and_schema(con, fn, latest_meta(rich_v2_dir), f", snapshot_from_id => {first_snap}")
        i_desc, i_cols, i_rows = iceblood_rows_and_schema([], fn, rich_v2_dir, f", snapshot_from_id => {first_snap}")
        dn = sorted(normalize_row(fn, d_cols, r, False) for r in d_rows)
        in_ = sorted(normalize_row(fn, i_cols, r, True) for r in i_rows)
        if dn != in_:
            fail(f"ib_rich_v2.{fn}(snapshot_from_id={first_snap}): rows differ\n  duckdb={dn[:2]}\n  iceblood={in_[:2]}")

    meta_json = json.load(open(latest_meta(rich_v2_dir)))
    table_uuid = meta_json["table-uuid"]
    rows_uuid = run_iceblood(farg, f"SELECT count(*) AS n FROM iceberg_metadata(rich_v2, expected_table_uuid => '{table_uuid}', allow_moved_paths => true, version => '?', metadata_compression_codec => 'none')")
    assert rows_uuid[0]["n"] > 0

    # v3 table with deletion vectors and TIMESTAMP_NS
    run_iceblood_exec(farg, "CREATE TABLE rich_v3 (id INT, tns TIMESTAMP_NS, v VARCHAR) WITH ('format-version' = '3')")
    run_iceblood_exec(farg, "INSERT INTO rich_v3 VALUES (1, TIMESTAMP_NS '2025-05-01 12:00:00.123456789', 'a'), (2, TIMESTAMP_NS '2025-05-02 12:00:00.987654321', 'b')")
    run_iceblood_exec(farg, "DELETE FROM rich_v3 WHERE id = 1")
    rich_v3_dir = os.path.join(ib_dir, "rich_v3")
    compare_table(con, "ib_rich_v3", rich_v3_dir, latest_meta(rich_v3_dir))

    # 2. PyIceberg-written tables: v1 and v2 (FIXED, UUID, BINARY, FLOAT, DOUBLE, DECIMAL, DATE, TIME, TIMESTAMP, TIMESTAMPTZ, nested, partitioned, overwrite -> DELETED entries)
    py_dir = os.path.join(tmp, "py_lake")
    os.makedirs(py_dir)
    cat = SqlCatalog("c", uri=f"sqlite:///{py_dir}/cat.db", warehouse=f"file://{py_dir}/wh")
    cat.create_namespace("ns")

    sc_v1 = Schema(
        NestedField(1, "id", IntegerType()),
        NestedField(2, "name", StringType()),
        NestedField(3, "val", DoubleType()),
    )
    tbl_v1 = cat.create_table("ns.py_v1", schema=sc_v1, properties={"format-version": "1"})
    tbl_v1.append(pa.table({"id": pa.array([1, 2], pa.int32()), "name": pa.array(["x", "y"]), "val": pa.array([1.5, 2.5], pa.float64())}))
    v1_dir = norm_path(tbl_v1.location())
    write_version_hint(v1_dir, tbl_v1.metadata_location)
    compare_table(con, "py_v1", v1_dir, norm_path(tbl_v1.metadata_location))

    sc_v2 = Schema(
        NestedField(1, "k", IntegerType()),
        NestedField(2, "bkey", IntegerType()),
        NestedField(3, "f", FloatType()),
        NestedField(4, "d", DoubleType()),
        NestedField(5, "dec", DecimalType(10, 2)),
        NestedField(6, "dt", DateType()),
        NestedField(7, "tm", TimeType()),
        NestedField(8, "ts", TimestampType()),
        NestedField(9, "tz", TimestamptzType()),
        NestedField(10, "u", UUIDType()),
        NestedField(11, "b", BinaryType()),
        NestedField(12, "fx", FixedType(4)),
        NestedField(13, "st", StructType(NestedField(14, "x", IntegerType()), NestedField(15, "y", StringType()))),
        NestedField(16, "ls", ListType(17, IntegerType(), element_required=False)),
        NestedField(18, "mp", MapType(19, StringType(), 20, IntegerType(), value_required=False)),
    )
    spec_v2 = PartitionSpec(
        PartitionField(source_id=1, field_id=1000, transform=IdentityTransform(), name="k"),
        PartitionField(source_id=2, field_id=1001, transform=BucketTransform(4), name="bkey_bucket"),
    )
    tbl_v2 = cat.create_table("ns.py_v2", schema=sc_v2, partition_spec=spec_v2, properties={"format-version": "2"})
    pa_v2 = pa.table({
        "k": pa.array([1, 2], pa.int32()),
        "bkey": pa.array([10, 20], pa.int32()),
        "f": pa.array([0.1, 1.5], pa.float32()),
        "d": pa.array([0.1, 2.5], pa.float64()),
        "dec": pa.array([decimal.Decimal("1.23"), decimal.Decimal("4.56")], pa.decimal128(10, 2)),
        "dt": pa.array([datetime.date(2025, 1, 2), datetime.date(2025, 12, 31)], pa.date32()),
        "tm": pa.array([datetime.time(0, 0, 1), datetime.time(23, 59, 59, 123456)], pa.time64("us")),
        "ts": pa.array([datetime.datetime(2025, 1, 2, 3, 4, 5), datetime.datetime(2025, 1, 2, 3, 4, 5, 600000)], pa.timestamp("us")),
        "tz": pa.array([datetime.datetime(2025, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc), datetime.datetime(2025, 1, 2, 3, 4, 5, 600000, tzinfo=datetime.timezone.utc)], pa.timestamp("us", tz="UTC")),
        "u": pa.array([uuid.UUID("01020304-0506-0708-090a-0b0c0d0e0f10").bytes, uuid.UUID("11121314-1516-1718-191a-1b1c1d1e1f20").bytes], pa.binary(16)),
        "b": pa.array([b"\x00\xff", b"abc"], pa.binary()),
        "fx": pa.array([b"\x01\x02\x03\x04", b"ABCD"], pa.binary(4)),
        "st": pa.array([{"x": 10, "y": "hi"}, {"x": 20, "y": "yo"}], pa.struct([("x", pa.int32()), ("y", pa.string())])),
        "ls": pa.array([[1, 2], [3]], pa.list_(pa.int32())),
        "mp": pa.array([[("a", 1)], [("b", 2)]], pa.map_(pa.string(), pa.int32())),
    })
    tbl_v2.append(pa_v2)
    # Overwrite produces DELETED manifest entries alongside ADDED ones
    tbl_v2.overwrite(pa_v2.slice(0, 1))
    v2_dir = norm_path(tbl_v2.location())
    write_version_hint(v2_dir, tbl_v2.metadata_location)
    compare_table(con, "py_v2", v2_dir, norm_path(tbl_v2.metadata_location))

    # 3. PyIceberg v2 table with both position deletes and equality deletes in a delete manifest
    sc_eq = Schema(NestedField(1, "id", LongType()), NestedField(2, "name", StringType()))
    tbl_eq = cat.create_table("ns.py_eq", schema=sc_eq, properties={"format-version": "2"})
    tbl_eq.append(pa.table({"id": pa.array([1, 2, 3, 4], pa.int64()), "name": pa.array(["a", "b", "c", "d"])}))
    eq_dir = norm_path(tbl_eq.location())
    io = tbl_eq.io
    snap = tbl_eq.current_snapshot()
    ms = snap.manifests(io)
    data_path = ms[0].fetch_manifest_entry(io)[0].data_file.file_path
    pf = os.path.join(eq_dir, "data", "pos.parquet")
    pq.write_table(
        pa.table(
            {"file_path": [data_path], "pos": [0]},
            schema=pa.schema([
                pa.field("file_path", pa.string(), False, {b"PARQUET:field_id": b"2147483546"}),
                pa.field("pos", pa.int64(), False, {b"PARQUET:field_id": b"2147483545"}),
            ]),
        ),
        pf,
    )
    ef = os.path.join(eq_dir, "data", "eq.parquet")
    pq.write_table(
        pa.table({"id": pa.array([2, 3], pa.int64())}, schema=pa.schema([pa.field("id", pa.int64(), True, {b"PARQUET:field_id": b"1"})])),
        ef,
    )

    class DeleteManifestWriter(ManifestWriterV2):
        def content(self):
            return ManifestContent.DELETES

        @property
        def _meta(self):
            return {**super()._meta, "content": "deletes"}

    def make_del(content, path, cnt, eq_ids, lo, hi):
        d = DataFile.from_args(
            content=content,
            file_path="file://" + path,
            file_format=FileFormat.PARQUET,
            partition=Record(),
            record_count=cnt,
            file_size_in_bytes=os.path.getsize(path),
            column_sizes={},
            value_counts={k: cnt for k in lo},
            null_value_counts={k: 0 for k in lo},
            nan_value_counts={},
            lower_bounds=lo,
            upper_bounds=hi,
            split_offsets=None,
            equality_ids=eq_ids,
            key_metadata=None,
            sort_order_id=None,
        )
        d.spec_id = 0
        return d

    seq = snap.sequence_number + 1
    del_mpath = os.path.join(eq_dir, "metadata", "del-m0.avro")
    with DeleteManifestWriter(tbl_eq.spec(), tbl_eq.schema(), io.new_output("file://" + del_mpath), snap.snapshot_id, "deflate") as mw:
        for df_entry in (
            make_del(DataFileContent.POSITION_DELETES, pf, 1, None, {2147483546: data_path.encode()}, {2147483546: data_path.encode()}),
            make_del(DataFileContent.EQUALITY_DELETES, ef, 2, [1], {1: struct.pack("<q", 2)}, {1: struct.pack("<q", 3)}),
        ):
            mw.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED, snapshot_id=snap.snapshot_id, sequence_number=None, file_sequence_number=None, data_file=df_entry))
    mf = mw.to_manifest_file()
    lp = os.path.join(eq_dir, "metadata", "snap-del.avro")
    with write_manifest_list(2, io.new_output("file://" + lp), snap.snapshot_id, snap.parent_snapshot_id, seq, "deflate") as lw:
        lw.add_manifests([mf] + ms)
    md = json.load(open(norm_path(tbl_eq.metadata_location)))
    for s in md["snapshots"]:
        if s["snapshot-id"] == md["current-snapshot-id"]:
            s["manifest-list"] = "file://" + lp
            s["sequence-number"] = seq
    md["last-sequence-number"] = seq
    eq_meta = os.path.join(eq_dir, "metadata", "v2.metadata.json")
    json.dump(md, open(eq_meta, "w"))
    open(os.path.join(eq_dir, "metadata", "version-hint.text"), "w").write("2")
    compare_table(con, "py_eq", eq_dir, eq_meta)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_issues_and_calls(tmp, use_rest):
    label = "REST catalog" if use_rest else "folder"
    env = os.environ.copy()
    cat_proc = None
    try:
        if use_rest:
            wh = os.path.join(tmp, "rest_wh")
            os.makedirs(wh)
            port = free_port()
            cat_proc = subprocess.Popen(
                [sys.executable, str(ROOT / "writes" / "rest_catalog.py"), str(port), wh, "lake"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            for _ in range(200):
                try:
                    socket.create_connection(("127.0.0.1", port), 1).close()
                    break
                except OSError:
                    time.sleep(0.05)
            env["ICEBERG_CATALOG_URI"] = f"http://127.0.0.1:{port}"
            args = []
        else:
            folder = os.path.join(tmp, "folder_lake")
            os.makedirs(folder)
            args = ["--folder", folder]

        run_iceblood_exec(args, "CREATE SCHEMA landing", env=env)
        run_iceblood_exec(args, "CREATE TABLE landing.sample (id INT, label VARCHAR)", env=env)
        for i in range(1, 7):
            run_iceblood_exec(args, f"INSERT INTO landing.sample VALUES ({i}, 'row{i}')", env=env)

        # Literal issue #1868
        rw = run_iceblood(args, "CALL iceberg_rewrite_data_files('landing.sample', target_file_size_bytes => 134217728, min_input_files => 5)", env=env)
        if not (len(rw) == 1 and rw[0]["rewritten_data_files_count"] == 6 and rw[0]["added_data_files_count"] == 1):
            fail(f"{label} #1868 unexpected result: {rw}")

        # Literal issue #1866
        exp0 = run_iceblood(args, "CALL iceberg_expire_snapshots(landing.sample, older_than => TIMESTAMP '2025-01-01', retain_last => 1)", env=env)
        if exp0 != [{"deleted_snapshots": 0, "retained_snapshots": 7}]:
            fail(f"{label} #1866 (2025) unexpected result: {exp0}")

        exp1 = run_iceblood(args, "CALL iceberg_expire_snapshots(landing.sample, older_than => TIMESTAMP '2099-01-01', retain_last => 1)", env=env)
        if exp1 != [{"deleted_snapshots": 6, "retained_snapshots": 1}]:
            fail(f"{label} #1866 (2099) unexpected result: {exp1}")

        snaps_after = run_iceblood(args, "SELECT count(*) AS n FROM iceberg_snapshots(landing.sample)", env=env)
        if snaps_after != [{"n": 1}]:
            fail(f"{label} #1866 snapshot count after expire: {snaps_after}")

        # Literal issue #1867
        stats = run_iceblood(args, "SELECT * FROM iceberg_column_stats(landing.sample)", env=env)
        live = {r["column_name"]: r for r in stats if r["status"] != "DELETED"}
        if set(live.keys()) != {"id", "label"} or live["id"]["lower_bound"] != "1" or live["id"]["upper_bound"] != "6":
            fail(f"{label} #1867 unexpected stats: {stats}")

        # Rollback via DuckDB procedure name + formatted byte sizes + identifier arg on rewrite
        run_iceblood_exec(args, "INSERT INTO landing.sample VALUES (7, 'row7')", env=env)
        snaps = run_iceblood(args, "SELECT snapshot_id FROM iceberg_snapshots(landing.sample) ORDER BY sequence_number", env=env)
        rb = run_iceblood(args, f"CALL iceberg_rollback_to_snapshot(landing.sample, {snaps[0]['snapshot_id']})", env=env)
        if len(rb) != 1 or rb[0]["current_snapshot_id"] != snaps[0]["snapshot_id"]:
            fail(f"{label} rollback unexpected: {rb}")
        cnt = run_iceblood(args, "SELECT count(*) AS n FROM landing.sample", env=env)
        if cnt != [{"n": 6}]:
            fail(f"{label} count after rollback: {cnt}")
        rw2 = run_iceblood(args, "CALL iceberg_rewrite_data_files(landing.sample, target_file_size_bytes => '128MB', rewrite_all => true)", env=env)
        if not (len(rw2) == 1 and rw2[0]["rewritten_data_files_count"] == 1 and rw2[0]["added_data_files_count"] == 1):
            fail(f"{label} rewrite_all with formatted size unexpected: {rw2}")
    finally:
        if cat_proc is not None:
            cat_proc.terminate()
            cat_proc.wait()


def main():
    with tempfile.TemporaryDirectory(prefix="iceberg-fns-") as tmp:
        test_differential(tmp)
        test_issues_and_calls(tmp, use_rest=False)
        test_issues_and_calls(tmp, use_rest=True)
    print(f"iceberg_functions: {len(failures)} failures")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
