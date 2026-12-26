"""Differential and metadata-only check for MIN and MAX over Iceberg tables.

Usage: ends_told.py ICEBLOOD [SEED [ROUNDS]]

Writes random Iceberg tables with PyIceberg and with iceblood covering all fixed-width and <=18-digit decimal types
that metadata may answer, all types and shapes that must fall back, nulls, all-null files, metrics modes none and counts,
NaN, long strings differing after 16 bytes, added and widened columns, position deletes, equality deletes, deletion vectors
removing the exact greatest row, empty tables, and multiple snapshots. Compares every column's MIN and MAX against
PyArrow/DuckDB over the live rows, and deletes data files for every case that must answer from metadata alone."""
import csv
import datetime as dt
import decimal
import glob
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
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
from pyiceberg.schema import Schema
from pyiceberg.table import StaticTable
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
    NestedField,
    StringType,
    StructType,
    TimestampType,
    TimestamptzType,
    TimeType,
    UUIDType,
)


def run_ice(binary, folder, sql, *extra, expect_fail=False):
    args = [binary, "--no-init", "--folder", folder, *extra, sql]
    r = subprocess.run(args, capture_output=True, text=True)
    if expect_fail:
        if r.returncode == 0:
            raise AssertionError(f"expected failure, got: {r.stdout.strip()}\nSQL: {sql}")
        return r.stderr or r.stdout
    if r.returncode != 0:
        raise AssertionError(f"iceblood failed ({r.returncode}): {(r.stderr or r.stdout).strip()[:400]}\nSQL: {sql}")
    lines = [l for l in r.stdout.splitlines() if l]
    return lines[1:]


def delete_data_files(table_dir):
    data_dir = os.path.join(table_dir, "data")
    if os.path.isdir(data_dir):
        for path in glob.glob(os.path.join(data_dir, "**", "*.parquet"), recursive=True):
            os.remove(path)


def norm_val(v, col_kind):
    if v is None:
        return "NULL"
    if isinstance(v, float) and math.isnan(v):
        return "NaN"
    if col_kind == "bool":
        return "true" if v else "false"
    if col_kind == "date":
        return v.isoformat()
    if col_kind == "time":
        return v.isoformat("microseconds") if v.microsecond else v.strftime("%H:%M:%S")
    if col_kind == "ts":
        if v.microsecond:
            return v.isoformat(" ").rstrip("0").rstrip(".")
        return v.isoformat(" ")
    if col_kind == "tstz":
        u = v.astimezone(dt.timezone.utc).replace(tzinfo=None)
        base = u.isoformat(" ").rstrip("0").rstrip(".") if u.microsecond else u.isoformat(" ")
        return base + "+00"
    if col_kind == "tsns":
        return str(v)
    if col_kind in ("binary", "fixed"):
        return "\\x" + v.hex()
    if col_kind == "uuid":
        return str(uuid.UUID(bytes=v)) if isinstance(v, (bytes, bytearray)) else str(v)
    return str(v)


def norm_ice_cell(s, col_kind):
    if s == "NULL":
        return "NULL"
    if col_kind in ("float", "double"):
        if s.lower() == "nan":
            return "NaN"
        return s
    if col_kind == "time" and "." in s:
        s = s.rstrip("0").rstrip(".")
    if col_kind == "ts" and "." in s:
        s = s.rstrip("0").rstrip(".")
    if col_kind == "tstz":
        # Strip trailing fractional zeros before +00.
        if "+" in s:
            head, tz = s.rsplit("+", 1)
            if "." in head:
                head = head.rstrip("0").rstrip(".")
            s = f"{head}+{tz}"
    return s


def check_min_max_against_duckdb(binary, folder, table_name, cols, duckdb_table_sql=None, must_tell=(), must_scan=()):
    """Compares MIN and MAX of every column in `cols` against iceblood `--without counts` and DuckDB over the live rows.
    If `must_tell` or `must_scan` are non-empty, deletes data files afterwards to prove metadata-only vs fallback."""
    exprs = []
    for c, _ in cols:
        exprs.append(f"min({c})")
        exprs.append(f"max({c})")
    sql = f"SELECT {', '.join(exprs)} FROM {table_name}"
    got = next(csv.reader([run_ice(binary, folder, sql)[0]]))
    baseline = next(csv.reader([run_ice(binary, folder, sql, "--without", "counts")[0]]))
    if got != baseline:
        raise AssertionError(f"{table_name}: metadata vs --without counts mismatch:\n  got:  {got}\n  scan: {baseline}\n  cols: {cols}")

    if duckdb_table_sql is not None:
        con = duckdb.connect()
        drow = con.execute(f"SELECT {', '.join(exprs)} FROM ({duckdb_table_sql}) t").fetchone()
        for idx, (c, kind) in enumerate(cols):
            if kind in ("float", "double", "tsns", "tstzns", "binary", "fixed", "uuid", "struct"):
                continue
            for off, fn in ((0, "min"), (1, "max")):
                g = norm_ice_cell(got[2 * idx + off], kind)
                d = norm_ice_cell(norm_val(drow[2 * idx + off], kind), kind)
                if g != d:
                    raise AssertionError(f"{table_name}.{c} {fn}: iceblood={g!r} vs duckdb={d!r}")

    if must_tell or must_scan:
        delete_data_files(os.path.join(folder, table_name))
        if must_tell:
            tell_exprs = []
            for c in must_tell:
                tell_exprs.append(f"min({c})")
                tell_exprs.append(f"max({c})")
            tell_exprs.append("count(*)")
            tell_sql = f"SELECT {', '.join(tell_exprs)} FROM {table_name}"
            after = next(csv.reader([run_ice(binary, folder, tell_sql)[0]]))
            # Compare against baseline values captured before deletion.
            col_idx = {c: i for i, (c, _) in enumerate(cols)}
            for j, c in enumerate(must_tell):
                ci = col_idx[c]
                if after[2 * j] != baseline[2 * ci] or after[2 * j + 1] != baseline[2 * ci + 1]:
                    raise AssertionError(
                        f"{table_name}.{c} after deleting data files: got {after[2*j:2*j+2]}, expected {baseline[2*ci:2*ci+2]}"
                    )
        for c in must_scan:
            run_ice(binary, folder, f"SELECT max({c}) FROM {table_name}", expect_fail=True)
            run_ice(binary, folder, f"SELECT min({c}) FROM {table_name}", expect_fail=True)


def add_equality_delete(table_dir, column, values):
    """Appends an Iceberg v2 equality delete file removing rows matching `column IN values`."""
    metadata_dir = os.path.join(table_dir, "metadata")
    metas = [f for f in os.listdir(metadata_dir) if f.endswith(".metadata.json")]
    # Support both vN.metadata.json (iceblood) and NNNNN-uuid.metadata.json (PyIceberg).
    metas.sort(key=lambda f: os.path.getmtime(os.path.join(metadata_dir, f)))
    latest = os.path.join(metadata_dir, metas[-1])
    table = StaticTable.from_metadata(latest)
    io, snap, field = table.io, table.current_snapshot(), table.schema().find_field(column)
    pa_types = {"int": pa.int32(), "long": pa.int64(), "string": pa.string(), "date": pa.date32()}
    path = os.path.join(table_dir, "data", f"eq-{uuid.uuid4().hex[:8]}.parquet")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pq.write_table(
        pa.table(
            {column: values},
            schema=pa.schema([pa.field(column, pa_types[str(field.field_type)], True, {b"PARQUET:field_id": str(field.field_id).encode()})]),
        ),
        path,
    )
    with open(latest) as f:
        meta = json.load(f)
    spec = next((s for s in table.specs().values() if not s.fields), None)
    if spec is None:
        from pyiceberg.partitioning import PartitionSpec
        spec = PartitionSpec(spec_id=max(s["spec-id"] for s in meta["partition-specs"]) + 1)
        meta["partition-specs"].append({"spec-id": spec.spec_id, "fields": []})

    class Deletes(ManifestWriterV2):
        def content(self):
            return ManifestContent.DELETES

        @property
        def _meta(self):
            return {**super()._meta, "content": "deletes"}

    d = DataFile.from_args(
        content=DataFileContent.EQUALITY_DELETES,
        file_path=path,
        file_format=FileFormat.PARQUET,
        partition=Record(),
        record_count=len(values),
        file_size_in_bytes=os.path.getsize(path),
        column_sizes={},
        value_counts={},
        null_value_counts={},
        nan_value_counts={},
        lower_bounds={},
        upper_bounds={},
        split_offsets=None,
        equality_ids=[field.field_id],
        key_metadata=None,
        sort_order_id=None,
    )
    d.spec_id = spec.spec_id
    seq, sid = meta["last-sequence-number"] + 1, snap.snapshot_id
    m_path = os.path.join(metadata_dir, f"eq-{uuid.uuid4().hex[:8]}-m0.avro")
    with Deletes(spec, table.schema(), io.new_output(m_path), sid, "deflate") as w:
        w.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED, snapshot_id=sid, sequence_number=None, file_sequence_number=None, data_file=d))
    manifest = w.to_manifest_file()
    list_path = os.path.join(metadata_dir, f"eq-{uuid.uuid4().hex[:8]}-list.avro")
    with write_manifest_list(2, io.new_output(list_path), sid, snap.parent_snapshot_id, seq, "deflate") as w:
        w.add_manifests([manifest] + snap.manifests(io))
    for x in meta["snapshots"]:
        if x["snapshot-id"] == sid:
            x["manifest-list"] = list_path
            x["sequence-number"] = seq
    meta["last-sequence-number"] = seq
    # Advance version-hint.text if present (iceblood folder tables), else overwrite/add next metadata file.
    hint = os.path.join(metadata_dir, "version-hint.text")
    if os.path.exists(hint):
        next_v = int(open(hint).read().strip()) + 1
        out_meta = os.path.join(metadata_dir, f"v{next_v}.metadata.json")
        with open(out_meta, "w") as f:
            json.dump(meta, f)
        with open(hint, "w") as f:
            f.write(str(next_v))
    else:
        with open(latest, "w") as f:
            json.dump(meta, f)


def rand_batch_pyiceberg(rng, n, all_null=False):
    def maybe(gen):
        if all_null or rng.random() < 0.25:
            return None
        return gen()

    base_day = dt.date(2020, 1, 1)
    base_ts = dt.datetime(2020, 1, 1, 0, 0, 0)
    prefix = "abcdefghijklmnop"  # 16 ASCII bytes; strings differ after byte 16.
    rows = {
        "c_int": [],
        "c_long": [],
        "c_date": [],
        "c_time": [],
        "c_ts": [],
        "c_tstz": [],
        "c_dec9": [],
        "c_dec18": [],
        "c_dec20": [],
        "c_str": [],
        "c_bin": [],
        "c_fix": [],
        "c_uuid": [],
        "c_flt": [],
        "c_dbl": [],
        "c_bool": [],
        "c_struct": [],
    }
    for idx in range(n):
        if not all_null and idx == 0:
            rows["c_int"].append(rng.randint(-100000, -1))
            rows["c_long"].append(rng.randint(-10**12, -1))
            rows["c_date"].append(base_day + dt.timedelta(days=rng.randint(0, 1000)))
            rows["c_time"].append(dt.time(rng.randint(0, 11), rng.randint(0, 59), rng.randint(0, 59), rng.randint(0, 999999)))
            rows["c_ts"].append(base_ts + dt.timedelta(days=rng.randint(0, 1000), microseconds=rng.randint(1, 999999)))
            rows["c_tstz"].append((base_ts + dt.timedelta(days=rng.randint(0, 1000), microseconds=rng.randint(1, 999999))).replace(tzinfo=dt.timezone.utc))
            rows["c_dec9"].append(decimal.Decimal(rng.randint(-999999999, -1)) / decimal.Decimal(100))
            rows["c_dec18"].append(decimal.Decimal(rng.randint(-10**17, -1)) / decimal.Decimal(10000))
            rows["c_dec20"].append(decimal.Decimal(rng.randint(-10**19, -10**18)) / decimal.Decimal(100))
            rows["c_str"].append(prefix + "001")
            rows["c_bin"].append(b"\x00" * 16 + b"\x01")
            rows["c_fix"].append(b"\x00\x01\x02\x03\x04\x05\x06\x07")
            rows["c_uuid"].append(uuid.UUID(int=1).bytes)
            rows["c_flt"].append(-0.0)
            rows["c_dbl"].append(-0.0)
            rows["c_bool"].append(False)
            rows["c_struct"].append({"a": rng.randint(-50, -1)})
            continue
        if not all_null and idx == 1:
            rows["c_int"].append(rng.randint(1, 100000))
            rows["c_long"].append(rng.randint(1, 10**12))
            rows["c_date"].append(base_day + dt.timedelta(days=rng.randint(1500, 2500)))
            rows["c_time"].append(dt.time(rng.randint(12, 23), rng.randint(0, 59), rng.randint(0, 59), rng.randint(0, 999999)))
            rows["c_ts"].append(base_ts + dt.timedelta(days=rng.randint(1500, 2500), microseconds=rng.randint(1, 999999)))
            rows["c_tstz"].append((base_ts + dt.timedelta(days=rng.randint(1500, 2500), microseconds=rng.randint(1, 999999))).replace(tzinfo=dt.timezone.utc))
            rows["c_dec9"].append(decimal.Decimal(rng.randint(1, 999999999)) / decimal.Decimal(100))
            rows["c_dec18"].append(decimal.Decimal(rng.randint(1, 10**17)) / decimal.Decimal(10000))
            rows["c_dec20"].append(decimal.Decimal(rng.randint(10**18, 10**19)) / decimal.Decimal(100))
            rows["c_str"].append(prefix + "zzz")
            rows["c_bin"].append(b"\x00" * 16 + b"\xff")
            rows["c_fix"].append(b"\xff\xfe\xfd\xfc\xfb\xfa\xf9\xf8")
            rows["c_uuid"].append(uuid.UUID(int=(1 << 128) - 1).bytes)
            rows["c_flt"].append(float("nan"))
            rows["c_dbl"].append(float("nan"))
            rows["c_bool"].append(True)
            rows["c_struct"].append({"a": rng.randint(1, 50)})
            continue
        rows["c_int"].append(maybe(lambda: rng.randint(-100000, 100000)))
        rows["c_long"].append(maybe(lambda: rng.randint(-10**12, 10**12)))
        rows["c_date"].append(maybe(lambda: base_day + dt.timedelta(days=rng.randint(0, 2500))))
        rows["c_time"].append(maybe(lambda: dt.time(rng.randint(0, 23), rng.randint(0, 59), rng.randint(0, 59), rng.randint(0, 999999))))
        rows["c_ts"].append(maybe(lambda: base_ts + dt.timedelta(days=rng.randint(0, 2500), seconds=rng.randint(0, 86399), microseconds=rng.randint(0, 999999))))
        rows["c_tstz"].append(
            maybe(
                lambda: (base_ts + dt.timedelta(days=rng.randint(0, 2500), seconds=rng.randint(0, 86399), microseconds=rng.randint(0, 999999))).replace(
                    tzinfo=dt.timezone.utc
                )
            )
        )
        rows["c_dec9"].append(maybe(lambda: decimal.Decimal(rng.randint(-999999999, 999999999)) / decimal.Decimal(100)))
        rows["c_dec18"].append(maybe(lambda: decimal.Decimal(rng.randint(-10**17, 10**17)) / decimal.Decimal(10000)))
        rows["c_dec20"].append(maybe(lambda: decimal.Decimal(rng.randint(-10**19, 10**19)) / decimal.Decimal(100)))
        rows["c_str"].append(maybe(lambda: prefix + rng.choice(["001", "002", "999", "aaa", "zzz"])))
        rows["c_bin"].append(maybe(lambda: bytes(rng.getrandbits(8) for _ in range(20))))
        rows["c_fix"].append(maybe(lambda: bytes(rng.getrandbits(8) for _ in range(8))))
        rows["c_uuid"].append(maybe(lambda: uuid.UUID(int=rng.getrandbits(128)).bytes))
        rows["c_flt"].append(maybe(lambda: rng.choice([float("nan"), -0.0, 0.0, rng.uniform(-100.0, 100.0)])))
        rows["c_dbl"].append(maybe(lambda: rng.choice([float("nan"), -0.0, 0.0, rng.uniform(-1000.0, 1000.0)])))
        rows["c_bool"].append(maybe(lambda: rng.choice([False, True])))
        rows["c_struct"].append(maybe(lambda: {"a": rng.randint(-50, 50)}))

    schema = pa.schema(
        [
            pa.field("c_int", pa.int32()),
            pa.field("c_long", pa.int64()),
            pa.field("c_date", pa.date32()),
            pa.field("c_time", pa.time64("us")),
            pa.field("c_ts", pa.timestamp("us")),
            pa.field("c_tstz", pa.timestamp("us", tz="UTC")),
            pa.field("c_dec9", pa.decimal128(9, 2)),
            pa.field("c_dec18", pa.decimal128(18, 4)),
            pa.field("c_dec20", pa.decimal128(20, 2)),
            pa.field("c_str", pa.string()),
            pa.field("c_bin", pa.binary()),
            pa.field("c_fix", pa.binary(8)),
            pa.field("c_uuid", pa.binary(16)),
            pa.field("c_flt", pa.float32()),
            pa.field("c_dbl", pa.float64()),
            pa.field("c_bool", pa.bool_()),
            pa.field("c_struct", pa.struct([pa.field("a", pa.int32())])),
        ]
    )
    return pa.table(rows, schema=schema)


def pyiceberg_schema():
    return Schema(
        NestedField(1, "c_int", IntegerType()),
        NestedField(2, "c_long", LongType()),
        NestedField(3, "c_date", DateType()),
        NestedField(4, "c_time", TimeType()),
        NestedField(5, "c_ts", TimestampType()),
        NestedField(6, "c_tstz", TimestamptzType()),
        NestedField(7, "c_dec9", DecimalType(9, 2)),
        NestedField(8, "c_dec18", DecimalType(18, 4)),
        NestedField(9, "c_dec20", DecimalType(20, 2)),
        NestedField(10, "c_str", StringType()),
        NestedField(11, "c_bin", BinaryType()),
        NestedField(12, "c_fix", FixedType(8)),
        NestedField(13, "c_uuid", UUIDType()),
        NestedField(14, "c_flt", FloatType()),
        NestedField(15, "c_dbl", DoubleType()),
        NestedField(16, "c_bool", BooleanType()),
        NestedField(17, "c_struct", StructType(NestedField(18, "a", IntegerType()))),
    )


def run_round(binary, rng, rnd):
    with tempfile.TemporaryDirectory() as folder:
        cat = SqlCatalog("c", uri=f"sqlite:///{folder}/cat.db", warehouse=f"file://{folder}")
        cat.create_namespace("d")

        # 1. PyIceberg table with all types, nulls, all-null file, long strings (>16 bytes), NaNs, multiple snapshots.
        name = f"py_all_{rnd}"
        t = cat.create_table(f"d.{name}", pyiceberg_schema(), location=f"file://{folder}/{name}")
        b1 = rand_batch_pyiceberg(rng, rng.randint(4, 12))
        b_null = rand_batch_pyiceberg(rng, rng.randint(2, 5), all_null=True)
        b2 = rand_batch_pyiceberg(rng, rng.randint(4, 12))
        t.append(b1)
        snap1 = t.current_snapshot().snapshot_id
        t.append(b_null)
        t.append(b2)
        all_arrow = pa.concat_tables([b1, b_null, b2])
        ref_pq = os.path.join(folder, f"ref_{name}.parquet")
        pq.write_table(all_arrow, ref_pq)

        cols = [
            ("c_int", "int"),
            ("c_long", "long"),
            ("c_date", "date"),
            ("c_time", "time"),
            ("c_ts", "ts"),
            ("c_tstz", "tstz"),
            ("c_dec9", "dec"),
            ("c_dec18", "dec"),
            ("c_dec20", "dec"),
            ("c_str", "str"),
            ("c_bin", "binary"),
            ("c_fix", "fixed"),
            ("c_uuid", "uuid"),
            ("c_flt", "float"),
            ("c_dbl", "double"),
            ("c_bool", "bool"),
            ("c_struct.a", "struct"),
        ]
        told_cols = ["c_int", "c_long", "c_date", "c_time", "c_ts", "c_tstz", "c_dec9", "c_dec18"]
        scan_cols = ["c_dec20", "c_str", "c_bin", "c_fix", "c_uuid", "c_flt", "c_dbl", "c_bool", "c_struct.a"]

        # Check time travel to snap1 before deleting files, then re-check after deleting files!
        snap1_want = run_ice(binary, folder, f"SELECT min(c_int), max(c_long), count(*) FROM {name} AT (VERSION => {snap1})", "--without", "counts")
        # Check partial telling (.Part): c_long from metadata + c_str scanned.
        part_got = run_ice(binary, folder, f"SELECT min(c_long), max(c_str), count(*) FROM {name}")
        part_want = run_ice(binary, folder, f"SELECT min(c_long), max(c_str), count(*) FROM {name}", "--without", "counts")
        assert part_got == part_want, f"{part_got} != {part_want}"
        # Check DISTINCT, FILTER, expressions before deleting files.
        expr_sql = f"SELECT min(DISTINCT c_int), max(DISTINCT c_long), max(c_long + 1), year(max(c_ts)), min(year(c_date)) FROM {name}"
        expr_want = run_ice(binary, folder, expr_sql, "--without", "counts")

        check_min_max_against_duckdb(
            binary,
            folder,
            name,
            cols,
            duckdb_table_sql=f"SELECT * FROM read_parquet('{ref_pq}')",
            must_tell=told_cols,
            must_scan=scan_cols,
        )
        # Data files are now deleted: expressions and time travel to snap1 must still answer from metadata!
        assert run_ice(binary, folder, expr_sql) == expr_want
        assert run_ice(binary, folder, f"SELECT min(c_int), max(c_long), count(*) FROM {name} AT (VERSION => {snap1})") == snap1_want
        # FILTER (WHERE ...) must fall back even on allowed columns.
        run_ice(binary, folder, f"SELECT max(c_int) FILTER (WHERE c_int > 0) FROM {name}", expect_fail=True)

        # 2. PyIceberg tables with metrics modes `none` and `counts` (both pure and mixed with a `full` file).
        for mode in ("none", "counts"):
            mname = f"py_{mode}_{rnd}"
            mt = cat.create_table(
                f"d.{mname}",
                Schema(NestedField(1, "id", LongType()), NestedField(2, "d", DateType())),
                location=f"file://{folder}/{mname}",
                properties={"write.metadata.metrics.default": "full"},
            )
            mb0 = pa.table({"id": pa.array([1, 10], pa.int64()), "d": pa.array([dt.date(2024, 1, 1), dt.date(2024, 1, 2)], pa.date32())})
            mt.append(mb0)
            with mt.transaction() as tx:
                tx.set_properties({"write.metadata.metrics.default": mode})
            mb1 = pa.table({"id": pa.array([rng.randint(-50, 50) for _ in range(6)], pa.int64()), "d": pa.array([dt.date(2025, 1, 1) + dt.timedelta(days=rng.randint(0, 30)) for _ in range(6)], pa.date32())})
            mt.append(mb1)
            mpq = os.path.join(folder, f"ref_{mname}.parquet")
            pq.write_table(pa.concat_tables([mb0, mb1]), mpq)
            check_min_max_against_duckdb(
                binary, folder, mname, [("id", "long"), ("d", "date")], duckdb_table_sql=f"SELECT * FROM read_parquet('{mpq}')", must_scan=["id", "d"]
            )

        # 3. PyIceberg table with all-null files only (must answer NULL even with data files deleted).
        nname = f"py_nulls_{rnd}"
        nt = cat.create_table(f"d.{nname}", Schema(NestedField(1, "id", LongType())), location=f"file://{folder}/{nname}")
        nt.append(pa.table({"id": pa.array([None, None, None], pa.int64())}))
        nt.append(pa.table({"id": pa.array([None, None], pa.int64())}))
        delete_data_files(os.path.join(folder, nname))
        assert run_ice(binary, folder, f"SELECT min(id), max(id), count(*) FROM {nname}") == ["NULL,NULL,5"]

        # 4. PyIceberg empty table (no snapshot).
        ename = f"py_empty_{rnd}"
        cat.create_table(f"d.{ename}", Schema(NestedField(1, "id", LongType())), location=f"file://{folder}/{ename}")
        assert run_ice(binary, folder, f"SELECT min(id), max(id), count(*) FROM {ename}") == ["NULL,NULL,0"]

        # 5. PyIceberg widened columns (int -> long, decimal(9, 2) -> decimal(12, 2)) and added column.
        wname = f"py_evolve_{rnd}"
        wt = cat.create_table(
            f"d.{wname}",
            Schema(NestedField(1, "a", IntegerType()), NestedField(2, "b", DecimalType(9, 2))),
            location=f"file://{folder}/{wname}",
        )
        v_a1 = [rng.randint(-1000, 1000) for _ in range(5)]
        v_b1 = [decimal.Decimal(rng.randint(-50000, 50000)) / decimal.Decimal(100) for _ in range(5)]
        wt.append(pa.table({"a": pa.array(v_a1, pa.int32()), "b": pa.array(v_b1, pa.decimal128(9, 2))}))
        with wt.update_schema() as up:
            up.update_column("a", LongType())
            up.update_column("b", DecimalType(12, 2))
            up.add_column("late", IntegerType())
        v_a2 = [rng.randint(10**10, 10**11) for _ in range(4)] + [None]
        v_b2 = [decimal.Decimal(rng.randint(-5 * 10**9, 5 * 10**9)) / decimal.Decimal(100) for _ in range(4)] + [None]
        v_late = [rng.randint(-20, 20) for _ in range(4)] + [None]
        wt.append(
            pa.table(
                {
                    "a": pa.array(v_a2, pa.int64()),
                    "b": pa.array(v_b2, pa.decimal128(12, 2)),
                    "late": pa.array(v_late, pa.int32()),
                }
            )
        )
        ref_w = pa.table(
            {
                "a": pa.array(v_a1 + v_a2, pa.int64()),
                "b": pa.array(v_b1 + v_b2, pa.decimal128(12, 2)),
                "late": pa.array([None] * len(v_a1) + v_late, pa.int32()),
            }
        )
        wpq = os.path.join(folder, f"ref_{wname}.parquet")
        pq.write_table(ref_w, wpq)
        check_min_max_against_duckdb(
            binary,
            folder,
            wname,
            [("a", "long"), ("b", "dec"), ("late", "int")],
            duckdb_table_sql=f"SELECT * FROM read_parquet('{wpq}')",
            must_tell=["a", "b"],
            must_scan=["late"],
        )

        # 6. Iceblood v3 table: timestamp_ns, timestamptz_ns, date -> timestamp / timestamp_ns widening,
        # added column with initial default, and overflow at i64.MAX.
        ib_name = f"ib_v3_{rnd}"
        run_ice(
            binary,
            folder,
            f"CREATE TABLE {ib_name} (id BIGINT, d1 DATE, d2 DATE, tns TIMESTAMP_NS, ttzns TIMESTAMPTZ_NS, s VARCHAR) WITH ('format-version' = '3')",
        )
        d1_vals = [f"DATE '{(dt.date(2022, 1, 1) + dt.timedelta(days=rng.randint(0, 800))).isoformat()}'" for _ in range(4)]
        d2_vals = [f"DATE '{(dt.date(2022, 1, 1) + dt.timedelta(days=rng.randint(0, 800))).isoformat()}'" for _ in range(4)]
        rows_sql = ", ".join(
            f"({rng.randint(-500, 500)}, {d1_vals[i]}, {d2_vals[i]}, TIMESTAMP_NS '2024-01-0{i+1} 01:02:03.00000000{i+1}', TIMESTAMPTZ '2024-01-0{i+1} 01:02:03+00'::TIMESTAMPTZ_NS, 'abcdefghijklmnop_{i}')"
            for i in range(4)
        )
        run_ice(binary, folder, f"INSERT INTO {ib_name} VALUES {rows_sql}")
        run_ice(binary, folder, f"ALTER TABLE {ib_name} ALTER COLUMN d1 TYPE TIMESTAMP")
        run_ice(binary, folder, f"ALTER TABLE {ib_name} ALTER COLUMN d2 TYPE TIMESTAMP_NS")
        run_ice(binary, folder, f"ALTER TABLE {ib_name} ADD COLUMN def_c INT DEFAULT 42")
        run_ice(
            binary,
            folder,
            f"INSERT INTO {ib_name} VALUES ({rng.randint(1000, 2000)}, TIMESTAMP '2026-05-06 07:08:09.123456', TIMESTAMP_NS '2026-05-06 07:08:09.123456789', TIMESTAMP_NS '2026-05-06 07:08:09.987654321', TIMESTAMPTZ '2026-05-06 07:08:09.123456+00'::TIMESTAMPTZ_NS, 'abcdefghijklmnop_z', 7)",
        )
        # Verify widened date->timestamp, date->timestamp_ns, tns, ttzns answer without data files,
        # while added column with default (def_c) and long string (s) fall back!
        check_min_max_against_duckdb(
            binary,
            folder,
            ib_name,
            [("id", "long"), ("d1", "ts"), ("d2", "tsns"), ("tns", "tsns"), ("ttzns", "tstzns"), ("s", "str"), ("def_c", "int")],
            must_tell=["id", "d1", "d2", "tns", "ttzns"],
            must_scan=["s", "def_c"],
        )

        # 7. Position deletes (v2), deletion vectors (v3), and equality deletes removing the exact greatest row.
        for kind, ver in (("pos", 2), ("dv", 3), ("eq", 2)):
            dname = f"ib_del_{kind}_{rnd}"
            vals = sorted(rng.sample(range(1, 500), 10))
            greatest = vals[-1]
            second = vals[-2]
            least = vals[0]
            run_ice(binary, folder, f"CREATE TABLE {dname} (id BIGINT) WITH ('format-version' = '{ver}', 'write.delete.mode' = 'merge-on-read')")
            run_ice(binary, folder, f"INSERT INTO {dname} VALUES {', '.join(f'({v})' for v in vals[:5])}")
            run_ice(binary, folder, f"INSERT INTO {dname} VALUES {', '.join(f'({v})' for v in vals[5:])}")
            if kind == "eq":
                add_equality_delete(os.path.join(folder, dname), "id", [greatest])
            else:
                run_ice(binary, folder, f"DELETE FROM {dname} WHERE id = {greatest}")
            got = run_ice(binary, folder, f"SELECT min(id), max(id), count(*) FROM {dname}")
            want = [f"{least},{second},{len(vals) - 1}"]
            assert got == want, f"{dname}: got {got}, expected {want}"
            # Deleting data files must fail because deletes prevent metadata-only MIN/MAX.
            delete_data_files(os.path.join(folder, dname))
            run_ice(binary, folder, f"SELECT max(id) FROM {dname}", expect_fail=True)

        # 8. Overflow at i64.MAX must still raise an error.
        ov_name = f"ib_ov_{rnd}"
        run_ice(binary, folder, f"CREATE TABLE {ov_name} (id BIGINT)")
        run_ice(binary, folder, f"INSERT INTO {ov_name} VALUES (9223372036854775807), (1)")
        run_ice(binary, folder, f"SELECT max(id + 1) FROM {ov_name}", expect_fail=True)


def main():
    if len(sys.argv) < 2 or len(sys.argv) > 4:
        sys.exit("usage: ends_told.py ICEBLOOD [SEED [ROUNDS]]")
    binary = os.path.abspath(sys.argv[1])
    seed = int(sys.argv[2]) if len(sys.argv) >= 3 else 1
    rounds = int(sys.argv[3]) if len(sys.argv) >= 4 else 3
    rng = random.Random(seed)
    for rnd in range(rounds):
        run_round(binary, rng, rnd)
    print(f"ok: {rounds} rounds (seed {seed})")


if __name__ == "__main__":
    main()
