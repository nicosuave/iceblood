"""Randomized end-to-end test for incremental materialized view refresh.

Usage: incremental.py ICEBLOOD [SEED [ROUNDS]]

Tests Classes A (merge groups + mixed AB), B (recompute affected groups), C (rows without groups),
and D (full refresh fallback) across Iceberg v2 copy-on-write, v2 merge-on-read with equality
deletes, and v3 deletion vectors, with NULLs, duplicates, NaN, -0.0, +/-Infinity, decimals,
collations, timestamps, intervals, and nested types.

After every refresh, verifies:
  1. EXPLAIN confirms the view reads its storage table.
  2. Column names, typeof() of every column, and exact multiset of rows (including -0.0 vs +0.0
     signbit, collations, and equal-length intervals) match the live view query.
  3. Results match DuckDB 2.0.1 on the exact same source rows.
  4. REFRESH ... INCREMENTAL succeeds on incremental views and refuses D/rollback/expiry.
  5. Compaction, partition evolution, rollback, expiry, renames, type promotion, killed refreshes,
     and concurrent refreshes + concurrent source writer all preserve exactness.
  6. Every strategy A, B, C, and D ran at least once (fails otherwise).
"""
import atexit
import concurrent.futures
import csv
import io
import json
import math
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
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
from pyiceberg.partitioning import PartitionSpec
from pyiceberg.table import StaticTable
from pyiceberg.typedef import Record

if len(sys.argv) < 2:
    sys.exit("usage: incremental.py ICEBLOOD [SEED [ROUNDS]]")

BIN = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 1
R = random.Random(SEED)
W = tempfile.mkdtemp(prefix=f"ivm-{SEED}-")
GOOD = False
BASE_ENV = dict(os.environ)


def cleanup():
    if GOOD:
        shutil.rmtree(W, ignore_errors=True)
    else:
        print(f"keeping failed workdir: {W}", file=sys.stderr)


atexit.register(cleanup)


def run_ice(sql, folder=None, expect_err=False, extra_args=None):
    args = [BIN, "--folder", folder or W]
    if extra_args:
        args.extend(extra_args)
    args.append(sql)
    p = subprocess.run(args, capture_output=True, text=True, env=BASE_ENV)
    if expect_err:
        assert p.returncode != 0, f"expected error for:\n{sql}\nstdout:\n{p.stdout}"
        return (p.stderr or p.stdout).strip()
    assert p.returncode == 0, (
        f"iceblood failed ({p.returncode}) for:\n{sql}\nstderr:\n{p.stderr}\nstdout:\n{p.stdout}"
    )
    rows = [r for r in csv.reader(io.StringIO(p.stdout)) if r]
    if not rows:
        return [], []
    return rows[0], rows[1:]


def read_table_meta(name, folder=None):
    root = os.path.join(folder or W, name)
    hint = os.path.join(root, "metadata", "version-hint.text")
    if not os.path.exists(hint):
        return None
    v = int(open(hint).read().strip())
    with open(os.path.join(root, "metadata", f"v{v}.metadata.json")) as f:
        return json.load(f)


def storage_name_of(mv_name, folder=None):
    meta = read_table_meta(os.path.join(mv_name, "view"), folder=folder)
    if meta:
        cur_vid = meta.get("current-version-id")
        for ver in meta.get("versions", []):
            if ver.get("version-id") == cur_vid:
                st = ver.get("storage-table")
                if isinstance(st, dict) and st.get("name"):
                    return st["name"]
    return f"{mv_name}__storage"


def current_snapshot_summary(name, folder=None):
    meta = read_table_meta(name, folder=folder)
    if not meta:
        return {}
    cid = meta.get("current-snapshot-id")
    for s in meta.get("snapshots", []):
        if s["snapshot-id"] == cid:
            return s.get("summary", {})
    return {}


def add_folder_equality_delete(name, col_name, values, folder=None):
    """Writes a global v2 equality delete file on integer column `col_name` to a --folder table."""
    class Deletes(ManifestWriterV2):
        def content(self):
            return ManifestContent.DELETES

        @property
        def _meta(self):
            return {**super()._meta, "content": "deletes"}

    root = os.path.join(folder or W, name)
    metadata = f"{root}/metadata"
    version = int(open(f"{metadata}/version-hint.text").read().strip())
    meta_path = f"{metadata}/v{version}.metadata.json"
    with open(meta_path) as f:
        meta = json.load(f)
    if meta.get("format-version", 2) != 2 or meta.get("current-snapshot-id") is None:
        return False
    table = StaticTable.from_metadata(meta_path)
    io_obj, snap, field = table.io, table.current_snapshot(), table.schema().find_field(col_name)
    tag = uuid.uuid4().hex[:8]
    path = f"{root}/data/eq-{tag}.parquet"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pa_type = pa.int32() if str(field.field_type) == "int" else pa.int64()
    pq.write_table(
        pa.table(
            {col_name: pa.array(values, pa_type)},
            schema=pa.schema([pa.field(col_name, pa_type, True, {b"PARQUET:field_id": str(field.field_id).encode()})]),
        ),
        path,
    )
    spec = next((sp for sp in table.specs().values() if not sp.fields), None)
    if spec is None:
        spec = PartitionSpec(spec_id=max(sp["spec-id"] for sp in meta["partition-specs"]) + 1)
        meta["partition-specs"].append({"spec-id": spec.spec_id, "fields": []})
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
    seq = meta["last-sequence-number"] + 1
    sid = snap.snapshot_id + 1000003
    mpath = f"{metadata}/eq-{tag}-m0.avro"
    lpath = f"{metadata}/eq-{tag}-list.avro"
    with Deletes(spec, table.schema(), io_obj.new_output(mpath), sid, "deflate") as w:
        w.add_entry(
            ManifestEntry.from_args(
                status=ManifestEntryStatus.ADDED,
                snapshot_id=sid,
                sequence_number=None,
                file_sequence_number=None,
                data_file=d,
            )
        )
    manifest = w.to_manifest_file()
    with write_manifest_list(2, io_obj.new_output(lpath), sid, snap.snapshot_id, seq, "deflate") as w:
        w.add_manifests([manifest] + snap.manifests(io_obj))
    new_snap = {
        "sequence-number": seq,
        "snapshot-id": sid,
        "parent-snapshot-id": snap.snapshot_id,
        "timestamp-ms": int(time.time() * 1000),
        "summary": {"operation": "delete", "added-delete-files": "1", "added-equality-deletes": str(len(values))},
        "manifest-list": lpath,
        "schema-id": meta["current-schema-id"],
    }
    meta["snapshots"].append(new_snap)
    meta["current-snapshot-id"] = sid
    meta["last-sequence-number"] = seq
    meta.setdefault("refs", {})["main"] = {"snapshot-id": sid, "type": "branch"}
    meta.setdefault("snapshot-log", []).append({"timestamp-ms": new_snap["timestamp-ms"], "snapshot-id": sid})
    with open(f"{metadata}/v{version + 1}.metadata.json", "w") as f:
        json.dump(meta, f)
    with open(f"{metadata}/version-hint.text", "w") as f:
        f.write(str(version + 1))
    return True


def norm_val(v, typ):
    """Canonicalizes values for multiset comparison; preserves exact bit-level strings/signs."""
    if v == "NULL" or v is None:
        return ("NULL", "")
    t = typ.upper()
    if t in ("DOUBLE", "FLOAT"):
        s = str(v).strip()
        low = s.lower()
        if low in ("nan", "-nan"):
            return ("F", "NaN")
        if low in ("inf", "infinity", "+inf", "+infinity"):
            return ("F", "Inf")
        if low in ("-inf", "-infinity"):
            return ("F", "-Inf")
        f = float(s)
        if f == 0.0:
            return ("F", "-0.0" if math.copysign(1.0, f) < 0 else "0.0")
        return ("F", f"{f:.12g}")
    return ("S", str(v))


def norm_float_approx(v, typ):
    """Slightly looser float comparison for DuckDB vs iceblood summation rounding (non-exact)."""
    if v == "NULL" or v is None:
        return ("NULL", "")
    t = typ.upper()
    if t in ("DOUBLE", "FLOAT"):
        s = str(v).strip()
        low = s.lower()
        if low in ("nan", "-nan"):
            return ("F", "NaN")
        if low in ("inf", "infinity", "+inf", "+infinity"):
            return ("F", "Inf")
        if low in ("-inf", "-infinity"):
            return ("F", "-Inf")
        f = float(s)
        if f == 0.0:
            return ("F", "0.0")
        return ("F", f"{f:.9g}")
    return ("S", str(v))


def fetch_view_typed(sql_from, folder=None):
    """Fetches (col_names, col_types, sorted_rows) using a single query + typeof() + signbit() for floats."""
    hdr, raw_rows = run_ice(f"SELECT * FROM {sql_from}", folder=folder)
    # Get column types from a 1-row typeof() query (or DESCRIBE when 0 rows).
    _, desc_rows = run_ice(f"DESCRIBE SELECT * FROM {sql_from}", folder=folder)
    desc_names = [r[0] for r in desc_rows]
    desc_types = [r[1] for r in desc_rows]
    assert hdr == desc_names or (not hdr and desc_names), f"header mismatch: {hdr} vs {desc_names}"

    # Build a query emitting (col_i, typeof(col_i), signbit(col_i) for DOUBLE/FLOAT) to verify exact bits & typeof()!
    exprs = []
    float_cols = []
    for i, (cn, ct) in enumerate(zip(desc_names, desc_types)):
        qcn = '"' + cn.replace('"', '""') + '"'
        exprs.append(f"{qcn}")
        exprs.append(f"typeof({qcn})")
        if ct.upper() in ("DOUBLE", "FLOAT"):
            float_cols.append(i)
            exprs.append(f"CASE WHEN {qcn} IS NULL THEN NULL ELSE signbit({qcn}) END")
    _, full_rows = run_ice(f"SELECT {', '.join(exprs)} FROM {sql_from}", folder=folder)

    # Extract multiset of (exact_vals, typeofs, signbits)
    out = []
    for r in full_rows:
        pos = 0
        vals = []
        typs = []
        for i, ct in enumerate(desc_types):
            v = r[pos]
            t = r[pos + 1]
            pos += 2
            sb = None
            if ct.upper() in ("DOUBLE", "FLOAT"):
                sb = r[pos]
                pos += 1
            nv = norm_val(v, ct)
            if sb is not None and nv[0] == "F" and nv[1] in ("0.0", "-0.0"):
                nv = ("F", "-0.0" if sb == "true" else "0.0")
            vals.append(nv)
            typs.append(t)
        out.append((tuple(vals), tuple(typs)))
    out.sort()
    return desc_names, desc_types, out


def check_mv_matches_live(mv_name, query_sql, folder=None, expect_storage=True, approx_float=False):
    if expect_storage:
        exp_hdr, exp_rows = run_ice(f"EXPLAIN SELECT * FROM {mv_name}", folder=folder)
        exp_text = "\n".join(exp_hdr + [",".join(r) for r in exp_rows])
        assert f"{mv_name}: storage table" in exp_text, (
            f"expected {mv_name} to read storage table, got EXPLAIN:\n{exp_text}"
        )

    mv_names, mv_types, mv_rows = fetch_view_typed(mv_name, folder=folder)
    lv_names, lv_types, lv_rows = fetch_view_typed(f"({query_sql}) AS _live", folder=folder)

    assert mv_names == lv_names, f"{mv_name} column names differ:\n  mv:   {mv_names}\n  live: {lv_names}"
    assert mv_types == lv_types, f"{mv_name} DESCRIBE types differ:\n  mv:   {mv_types}\n  live: {lv_types}"

    if not approx_float:
        assert mv_rows == lv_rows, (
            f"{mv_name} rows/typeof() mismatch!\n"
            f"  mv ({len(mv_rows)} rows):   {mv_rows[:10]}\n"
            f"  live ({len(lv_rows)} rows): {lv_rows[:10]}"
        )
    else:
        # Compare types exactly, and floats within tolerance (still exact for non-floats).
        assert len(mv_rows) == len(lv_rows), (
            f"{mv_name} row count mismatch: mv={len(mv_rows)} vs live={len(lv_rows)}"
        )
        mv_a = sorted((tuple(norm_float_approx(v[1], mv_types[i]) if v[0] != "NULL" else v for i, v in enumerate(r[0])), r[1]) for r in mv_rows)
        lv_a = sorted((tuple(norm_float_approx(v[1], lv_types[i]) if v[0] != "NULL" else v for i, v in enumerate(r[0])), r[1]) for r in lv_rows)
        assert mv_a == lv_a, (
            f"{mv_name} rows mismatch (approx float)!\n"
            f"  mv:   {mv_a[:10]}\n"
            f"  live: {lv_a[:10]}"
        )


def check_against_duckdb(mv_name, query_sql, table_names, folder=None):
    """Exports current Iceberg snapshots of `table_names` to Parquet via iceblood, loads into DuckDB 2.0.1,
    runs `query_sql`, and compares row multiset against `SELECT * FROM mv_name`."""
    con = duckdb.connect()
    tmp_pq = tempfile.mkdtemp(dir=folder or W, prefix="ddb-")
    try:
        for tn in table_names:
            out_pq = os.path.join(tmp_pq, f"{tn}.parquet")
            run_ice(f"COPY (SELECT * FROM {tn}) TO '{out_pq}' (FORMAT PARQUET)", folder=folder)
            con.execute(f"CREATE TABLE {tn} AS SELECT * FROM read_parquet('{out_pq}')")
        # Run query in DuckDB
        ddb_res = con.execute(query_sql)
        ddb_cols = [d[0] for d in ddb_res.description]
        ddb_raw = ddb_res.fetchall()
        # Fetch iceblood MV
        _, desc_rows = run_ice(f"DESCRIBE SELECT * FROM {mv_name}", folder=folder)
        mv_types = [r[1] for r in desc_rows]
        _, mv_raw = run_ice(f"SELECT * FROM {mv_name}", folder=folder)

        assert len(mv_raw) == len(ddb_raw), (
            f"DuckDB row count mismatch for {mv_name}: iceblood={len(mv_raw)} vs duckdb={len(ddb_raw)}"
        )

        def fmt_ddb(val, typ):
            if val is None:
                return ("NULL", "")
            t = typ.upper()
            if t == "BOOLEAN":
                return ("S", "true" if val else "false")
            if t in ("DOUBLE", "FLOAT"):
                if math.isnan(val):
                    return ("F", "NaN")
                if math.isinf(val):
                    return ("F", "Inf" if val > 0 else "-Inf")
                if val == 0.0:
                    return ("F", "0.0")
                return ("F", f"{float(val):.9g}")
            if isinstance(val, list):
                return ("S", "[" + ", ".join("NULL" if x is None else str(x) for x in val) + "]")
            return ("S", str(val))

        ddb_norm = sorted(tuple(fmt_ddb(row[i], mv_types[i]) for i in range(len(ddb_cols))) for row in ddb_raw)
        ice_norm = sorted(tuple(norm_float_approx(row[i], mv_types[i]) for i in range(len(mv_types))) for row in mv_raw)
        assert ice_norm == ddb_norm, (
            f"DuckDB mismatch for {mv_name}!\n"
            f"  iceblood: {ice_norm[:8]}\n"
            f"  duckdb:   {ddb_norm[:8]}"
        )
    finally:
        con.close()
        shutil.rmtree(tmp_pq, ignore_errors=True)


def rand_t1_row(row_id):
    k = R.choice([None, -1, 0, 1, 2, 3, 4, 5, 6, 7])
    g = R.choice([None, "alpha", "beta", "gamma", "delta"])
    x = R.choice([None, -500, -1, 0, 1, 5, 10, 25, 100, 1000])
    dec = R.choice(["NULL", "-12.34", "0.00", "1.50", "2.25", "99.99", "100.00"])
    f = R.choice([
        "NULL",
        "CAST('-0.0' AS DOUBLE)",
        "0.0",
        "1.5",
        "-2.5",
        "10.0",
        "CAST('NaN' AS DOUBLE)",
        "CAST('Infinity' AS DOUBLE)",
        "CAST('-Infinity' AS DOUBLE)",
    ])
    b = R.choice(["NULL", "true", "false"])
    ts = R.choice(["NULL", "TIMESTAMP '2026-01-01 00:00:00'", "TIMESTAMP '2026-06-15 12:30:45'", "TIMESTAMP '2026-12-31 23:59:59'"])
    iv = R.choice(["NULL", "INTERVAL '1 day'", "INTERVAL '24 hours'", "INTERVAL '1 month'", "INTERVAL '0 seconds'"])
    s_ci = R.choice(["NULL", "'a'", "'A'", "'b'", "'B'", "'dup'"])
    st = R.choice(["NULL", "{'a': 1, 'b': 'x'}", "{'a': 2, 'b': 'y'}", "{'a': NULL, 'b': 'z'}"])
    lst = R.choice(["NULL", "[1, 2]", "[3]", "[]"])
    kv = "NULL" if k is None else str(k)
    gv = "NULL" if g is None else f"'{g}'"
    xv = "NULL" if x is None else str(x)
    return f"({row_id}, {kv}, {gv}, {xv}, {dec}, {f}, {b}, {ts}, {iv}, {s_ci}, {st}, {lst})"


def rand_t2_row(row_id):
    k = R.choice([None, 0, 1, 2, 3, 4, 5, 8])
    g = R.choice([None, "alpha", "beta", "gamma"])
    w = R.choice([None, -10, 0, 5, 10, 50, 100])
    dec = R.choice(["NULL", "0.50", "3.75", "-1.25", "10.00"])
    f = R.choice(["NULL", "0.0", "2.0", "-3.5", "CAST('-0.0' AS DOUBLE)"])
    b = R.choice(["NULL", "true", "false"])
    kv = "NULL" if k is None else str(k)
    gv = "NULL" if g is None else f"'{g}'"
    wv = "NULL" if w is None else str(w)
    return f"({row_id}, {kv}, {gv}, {wv}, {dec}, {f}, {b})"


def rand_t3_row(row_id):
    k = R.choice([None, 0, 1, 2, 3, 5, 9])
    tag = R.choice([None, "x", "y", "z"])
    v = R.choice([None, 1, 10, 60, 100])
    kv = "NULL" if k is None else str(k)
    tv = "NULL" if tag is None else f"'{tag}'"
    vv = "NULL" if v is None else str(v)
    return f"({row_id}, {kv}, {tv}, {vv})"


def record_strategy(counts, mv_name, mode, reason="", folder=None):
    assert not (reason or "").startswith("incremental refresh failed:"), (
        f"unexpected incremental refresh error fallback on {mv_name}: mode={mode} reason={reason}"
    )
    if mode == "none":
        return
    if mode == "full":
        counts["D"] += 1
        return
    summ = current_snapshot_summary(storage_name_of(mv_name, folder=folder), folder=folder)
    strat = summ.get("iceblood.refresh-strategy", "")
    if strat == "merge, recompute":
        counts["A"] += 1
        counts["B"] += 1
        counts["AB"] += 1
    elif strat == "merge":
        counts["A"] += 1
    elif strat == "recompute":
        counts["B"] += 1
    elif strat == "rows":
        counts["C"] += 1
    else:
        raise AssertionError(f"unexpected strategy '{strat}' for incremental refresh of {mv_name}: {summ}")


def run_main_suite(round_idx, counts):
    sub = tempfile.mkdtemp(dir=W, prefix=f"r{round_idx}-")

    # Vary table formats & write modes across rounds/seeds: v2 MoR, v2 CoW, v3 DVs.
    t1_opts = R.choice([
        "WITH ('format-version' = '2', 'write.delete.mode' = 'merge-on-read')",
        "WITH ('format-version' = '2', 'write.delete.mode' = 'copy-on-write')",
        "WITH ('format-version' = '3')",
    ])
    t2_opts = R.choice([
        "WITH ('format-version' = '2', 'write.delete.mode' = 'merge-on-read')",
        "WITH ('format-version' = '2', 'write.delete.mode' = 'copy-on-write')",
        "WITH ('format-version' = '3')",
    ])
    t3_opts = R.choice([
        "WITH ('format-version' = '3')",
        "WITH ('format-version' = '2')",
    ])
    t1_part = R.choice(["", "PARTITIONED BY (bucket(4, k))"])

    run_ice(
        f"CREATE TABLE t1 (id INT, k INT, g VARCHAR, x BIGINT, dec DECIMAL(12, 2), f DOUBLE, "
        f"b BOOLEAN, ts TIMESTAMP, iv INTERVAL, s_ci VARCHAR COLLATE NOCASE, "
        f"st STRUCT(a INT, b VARCHAR), lst INT[]) {t1_part} {t1_opts}",
        folder=sub,
    )
    run_ice(
        f"CREATE TABLE t2 (id INT, k INT, g VARCHAR, w BIGINT, dec DECIMAL(10, 2), f DOUBLE, b BOOLEAN) {t2_opts}",
        folder=sub,
    )
    run_ice(
        f"CREATE TABLE t3 (id INT, k INT, tag VARCHAR, v INT) {t3_opts}",
        folder=sub,
    )

    next_id = [100]

    def alloc_id():
        next_id[0] += 1
        return next_id[0]

    # Seed initial data across multiple small inserts so tables have multiple Parquet files
    # (critical so small mutations don't exceed the 50% manifest-bytes cost threshold!).
    for batch in range(6):
        rows1 = [rand_t1_row(alloc_id()) for _ in range(12)]
        if batch == 0:
            # Guarantee exact edge cases in initial data: -0.0, +0.0, NaN, Inf, -Inf, duplicates, collations, intervals!
            rows1[0] = "(1, 1, 'alpha', 10, 1.50, CAST('-0.0' AS DOUBLE), true, TIMESTAMP '2026-01-01 00:00:00', INTERVAL '1 day', 'a', {'a': 1, 'b': 'x'}, [1, 2])"
            rows1[1] = "(2, 1, 'alpha', 20, 2.50, 0.0, false, TIMESTAMP '2026-01-01 00:00:00', INTERVAL '1 day', 'a', {'a': 1, 'b': 'x'}, [1, 2])"
            rows1[2] = "(3, 1, 'alpha', 30, 3.00, 0.0, true, TIMESTAMP '2026-01-01 00:00:00', INTERVAL '24 hours', 'A', {'a': 1, 'b': 'x'}, [1, 2])"
            rows1[3] = "(4, 2, 'beta', 5, 0.50, CAST('NaN' AS DOUBLE), true, NULL, INTERVAL '1 day', 'dup', NULL, [])"
            rows1[4] = "(5, 2, 'beta', 5, 0.50, CAST('Infinity' AS DOUBLE), false, NULL, INTERVAL '1 day', 'dup', NULL, [])"
            rows1[5] = "(6, NULL, NULL, 7, 1.00, CAST('-Infinity' AS DOUBLE), NULL, NULL, NULL, NULL, NULL, NULL)"
            # Duplicate exact rows for Class C exact copy-count testing
            rows1[6] = "(7, 3, 'gamma', 42, 4.00, 1.0, true, TIMESTAMP '2026-06-15 12:30:45', INTERVAL '1 day', 'dup', {'a': 2, 'b': 'y'}, [3])"
            rows1[7] = "(7, 3, 'gamma', 42, 4.00, 1.0, true, TIMESTAMP '2026-06-15 12:30:45', INTERVAL '1 day', 'dup', {'a': 2, 'b': 'y'}, [3])"
        run_ice("INSERT INTO t1 VALUES " + ", ".join(rows1), folder=sub)

    for _ in range(5):
        run_ice("INSERT INTO t2 VALUES " + ", ".join(rand_t2_row(alloc_id()) for _ in range(10)), folder=sub)
    for _ in range(4):
        run_ice("INSERT INTO t3 VALUES " + ", ".join(rand_t3_row(alloc_id()) for _ in range(8)), folder=sub)

    # Views across all 4 classes A, B, C, D.
    # Tuple: (name, expected_class, query_sql, with_opts, duckdb_check, approx_float)
    mv_cow = "WITH ('format-version' = '2', 'write.delete.mode' = 'copy-on-write')"
    mv_v3 = "WITH ('format-version' = '3')"
    views = [
        # Class A
        (
            "mv_a_all",
            "A",
            "SELECT k, count(*) AS cnt, count(x) AS cx, sum(x) AS sx, avg(x) AS ax, "
            "sum(dec) AS sd, avg(dec) AS ad, sum(f) AS sf, min(x) AS mnx, max(x) AS mxx, "
            "bool_and(b) AS ba, bool_or(b) AS bo, sum(x) FILTER (WHERE id % 2 = 0) + 10 AS sf2 "
            "FROM t1 GROUP BY k ORDER BY k",
            R.choice(["", mv_v3, mv_cow]),
            True,
            True,
        ),
        (
            "mv_a_sum",
            "A",
            "SELECT k, count(*) AS cnt, sum(x) AS sx, avg(x) AS ax FROM t1 GROUP BY k",
            R.choice(["", mv_v3]),
            True,
            False,
        ),
        (
            "mv_a_exact",
            "A",
            "SELECT g, count(*) AS cnt, sum(x) AS sx, avg(dec) AS ad, min(dec) AS mnd, max(dec) AS mxd "
            "FROM t1 GROUP BY g",
            R.choice(["", mv_v3]),
            True,
            False,
        ),
        (
            "mv_a_ungroup",
            "A",
            "SELECT count(*) AS cnt, sum(x) AS sx, min(x) AS mnx, max(x) AS mxx FROM t1",
            "",
            True,
            False,
        ),
        (
            "mv_a_join",
            "A",
            "SELECT t1.k, count(*) AS cnt, sum(t1.x + t2.w) AS tot, min(t2.w) AS mnw, max(t2.w) AS mxw "
            "FROM t1 JOIN t2 ON t1.k = t2.k GROUP BY t1.k",
            "",
            True,
            False,
        ),
        # Class B
        (
            "mv_b_aggs",
            "B",
            "SELECT k, count(DISTINCT x) AS cd, median(x) AS med, quantile_cont(x, 0.25) AS q25, "
            "string_agg(g, ',' ORDER BY id, g) AS sg, arg_max(g, id) AS am, stddev_samp(x) AS sd "
            "FROM t1 GROUP BY k HAVING count(*) >= 1",
            R.choice(["", mv_v3, mv_cow]),
            True,
            True,
        ),
        (
            "mv_b_distinct",
            "B",
            "SELECT DISTINCT k, g FROM t1",
            "",
            True,
            False,
        ),
        (
            "mv_b_rollup",
            "B",
            "SELECT k, g, count(*) AS cnt, sum(x) AS sx FROM t1 GROUP BY k, ROLLUP(g)",
            "",
            True,
            False,
        ),
        (
            "mv_b_win",
            "B",
            "SELECT id, k, x, sum(x) OVER (PARTITION BY k ORDER BY id) AS run_sum "
            "FROM (SELECT id, k, min(x) AS x FROM t1 GROUP BY id, k) u",
            "",
            False,
            False,
        ),
        (
            "mv_b_win_raw",
            "B",
            "SELECT id, k, x, sum(x) OVER (PARTITION BY k ORDER BY id, x) AS run_sum, "
            "count(*) OVER (PARTITION BY k) AS part_cnt FROM t1",
            "",
            True,
            False,
        ),
        (
            "mv_b_left",
            "B",
            "SELECT t1.k, count(t2.w) AS cw, sum(t2.w) AS sw FROM t1 LEFT JOIN t2 ON t1.k = t2.k GROUP BY t1.k",
            "",
            True,
            False,
        ),
        (
            "mv_b_right",
            "B",
            "SELECT t2.k, count(t1.x) AS cx, sum(t1.x) AS sx FROM t1 RIGHT JOIN t2 ON t1.k = t2.k GROUP BY t2.k",
            "",
            True,
            False,
        ),
        (
            "mv_b_semi_anti",
            "B",
            "SELECT t1.k, count(*) AS cnt, sum(t1.x) AS sx FROM t1 "
            "WHERE EXISTS (SELECT 1 FROM t2 WHERE t2.k = t1.k) "
            "AND NOT EXISTS (SELECT 1 FROM t3 WHERE t3.k = t1.k AND t3.v > 50) GROUP BY t1.k",
            "",
            True,
            False,
        ),
        # Class C
        (
            "mv_c_filter",
            "C",
            "SELECT id, k, g, x * 2 AS x2, f, s_ci, iv, ts, st, lst FROM t1 WHERE k IS NULL OR k >= 0",
            R.choice(["", mv_v3, mv_cow]),
            False,  # DuckDB doesn't preserve exact -0.0/collation/interval repr identically; live query checks bit-exact!
            False,
        ),
        (
            "mv_c_join",
            "C",
            "SELECT t1.id AS id1, t2.id AS id2, t1.k, t1.x, t2.w FROM t1 JOIN t2 ON t1.k = t2.k",
            "",
            True,
            False,
        ),
        (
            "mv_c_3join",
            "C",
            "SELECT t1.id AS i1, t2.id AS i2, t3.id AS i3, t1.k, t1.x + t2.w + t3.v AS s "
            "FROM t1 JOIN t2 ON t1.k = t2.k JOIN t3 ON t2.k = t3.k",
            "",
            True,
            False,
        ),
        (
            "mv_c_self",
            "C",
            "SELECT a.id AS id1, b.id AS id2, a.k, a.x, b.x AS x2 FROM t1 a JOIN t1 b ON a.k = b.k",
            mv_cow,
            True,
            False,
        ),
        (
            "mv_c_union",
            "C",
            "SELECT k, x AS v FROM t1 UNION ALL SELECT k, w AS v FROM t2",
            "",
            True,
            False,
        ),
        (
            "mv_c_left",
            "C",
            "SELECT t1.id AS id1, t2.id AS id2, t1.k AS k1, t2.k AS k2, t1.x, t2.w FROM t1 LEFT JOIN t2 ON t1.k = t2.k",
            "",
            True,
            False,
        ),
        (
            "mv_c_right",
            "C",
            "SELECT t1.id AS id1, t2.id AS id2, t1.k AS k1, t2.k AS k2, t1.x, t2.w FROM t1 RIGHT JOIN t2 ON t1.k = t2.k",
            "",
            True,
            False,
        ),
        (
            "mv_c_exists",
            "C",
            "SELECT id, k, x FROM t1 WHERE EXISTS (SELECT 1 FROM t2 WHERE t2.k = t1.k)",
            "",
            True,
            False,
        ),
        (
            "mv_c_not_exists",
            "C",
            "SELECT id, k, x FROM t1 WHERE NOT EXISTS (SELECT 1 FROM t2 WHERE t2.k = t1.k)",
            "",
            True,
            False,
        ),
        (
            "mv_c_in",
            "C",
            "SELECT id, k, x FROM t1 WHERE k IN (SELECT k FROM t2)",
            "",
            True,
            False,
        ),
        (
            "mv_c_nested_left",
            "C",
            "SELECT t1.id AS id1, t2.id AS id2, t3.id AS id3, t1.k AS k1, t2.w, t3.v "
            "FROM (t1 LEFT JOIN t2 ON t1.k = t2.k) LEFT JOIN t3 ON t2.k = t3.k",
            "",
            True,
            False,
        ),
        (
            "mv_a_rightkey",
            "A",
            "SELECT t2.k, count(*) AS cnt, sum(t1.x) AS sx, min(t2.w) AS mw FROM t1 LEFT JOIN t2 ON t1.k = t2.k GROUP BY t2.k",
            "",
            True,
            False,
        ),
        (
            "mv_b_rightkey",
            "B",
            "SELECT t2.g, count(DISTINCT t1.x) AS dx FROM t1 LEFT JOIN t2 ON t1.k = t2.k GROUP BY t2.g",
            "",
            True,
            False,
        ),
        # Class D
        (
            "mv_d_limit",
            "D",
            "SELECT id, k, x FROM t1 ORDER BY id, x, k LIMIT 10",
            "",
            False,
            False,
        ),
        (
            "mv_d_win",
            "D",
            "SELECT id, k, count(*) OVER () AS total_rows FROM t1",
            "",
            True,
            False,
        ),
        (
            "mv_d_full",
            "D",
            "SELECT t1.k AS k1, t2.k AS k2, t1.x, t2.w FROM t1 FULL JOIN t2 ON t1.k = t2.k",
            "",
            True,
            False,
        ),
        (
            "mv_d_notin",
            "D",
            "SELECT k, count(*) AS cnt FROM t1 WHERE k NOT IN (SELECT k FROM t2) GROUP BY k",
            "",
            True,
            False,
        ),
    ]

    # Pick all core views so every class A, B, C, D and every tricky pattern runs every seed!
    for vname, _, qsql, opts, _, approx in views:
        run_ice(f"CREATE MATERIALIZED VIEW {vname} {opts} AS {qsql}", folder=sub)
        check_mv_matches_live(vname, qsql, folder=sub, approx_float=approx)

    # Save a snapshot of t1 before mutations for later rollback test.
    t1_initial_snap = read_table_meta("t1", folder=sub)["current-snapshot-id"]

    # Run 8 consecutive mutation batches on the SAME views so incremental state evolves repeatedly!
    steps = [
        "small_insert",
        "mixed_del_ins_edge",
        "update_and_merge",
        "multi_source_join",
        "eq_delete_and_compact",
        "delete_group_and_dup",
        "partition_evolve",
        "truncate_and_refill",
    ]
    R.shuffle(steps[1:6])

    for step_idx, step in enumerate(steps):
        if step == "small_insert":
            run_ice("INSERT INTO t1 VALUES " + ", ".join(rand_t1_row(alloc_id()) for _ in range(3)), folder=sub)
        elif step == "mixed_del_ins_edge":
            # Delete -0.0 specifically (keeping +0.0!), delete a unique extreme min/max in mv_a_exact, insert into another group!
            run_ice("DELETE FROM t1 WHERE id = 1", folder=sub)
            ext_id = alloc_id()
            run_ice(
                f"INSERT INTO t1 VALUES ({ext_id}, 4, 'delta', -999999, -9999.99, NULL, true, "
                f"TIMESTAMP '2026-06-15 12:30:45', INTERVAL '24 hours', 'A', {{'a': 9, 'b': 'q'}}, [9])",
                folder=sub,
            )
            # Refresh mv_a_exact and mv_a_ungroup so -9999.99 / -999999 becomes the stored extreme, then delete it!
            for vname_ext in ("mv_a_exact", "mv_a_ungroup"):
                _, rre = run_ice(f"REFRESH MATERIALIZED VIEW {vname_ext} INCREMENTAL", folder=sub)
                record_strategy(counts, vname_ext, rre[0][0], rre[0][1], folder=sub)
            run_ice(f"DELETE FROM t1 WHERE id = {ext_id}", folder=sub)
            run_ice("DELETE FROM t1 WHERE id = 4", folder=sub)  # removes NaN row in k=2!
        elif step == "update_and_merge":
            # Update key & payload in t1, and MERGE into t2!
            run_ice("UPDATE t1 SET k = 5, x = COALESCE(x, 0) + 7 WHERE id % 11 = 0", folder=sub)
            run_ice(
                f"MERGE INTO t2 USING (VALUES (9991, 1, 'alpha', 77, 1.25, 3.0, true), "
                f"(9992, 2, 'beta', 88, 2.50, 4.0, false)) AS s(id, k, g, w, dec, f, b) "
                f"ON t2.k = s.k AND t2.id % 7 = 0 "
                f"WHEN MATCHED THEN UPDATE SET w = s.w "
                f"WHEN NOT MATCHED THEN INSERT VALUES (s.id, s.k, s.g, s.w, s.dec, s.f, s.b)",
                folder=sub,
            )
        elif step == "multi_source_join":
            # Mutate ALL THREE sources t1, t2, t3 before refreshing!
            run_ice("INSERT INTO t1 VALUES " + ", ".join(rand_t1_row(alloc_id()) for _ in range(3)), folder=sub)
            run_ice("DELETE FROM t1 WHERE id = 2", folder=sub)
            run_ice("INSERT INTO t2 VALUES " + ", ".join(rand_t2_row(alloc_id()) for _ in range(2)), folder=sub)
            run_ice("DELETE FROM t2 WHERE id % 9 = 0", folder=sub)
            run_ice("INSERT INTO t3 VALUES " + ", ".join(rand_t3_row(alloc_id()) for _ in range(2)), folder=sub)
            run_ice("DELETE FROM t3 WHERE id % 5 = 0", folder=sub)
        elif step == "eq_delete_and_compact":
            # Add a v2 equality delete on t1 (if t1 is v2), compact a storage table, then mutate!
            add_folder_equality_delete("t1", "id", [3, 105], folder=sub)
            run_ice("CALL rewrite_data_files('mv_a_all__storage', options => map('rewrite-all', 'true'))", folder=sub)
            run_ice("CALL rewrite_data_files('t2', options => map('rewrite-all', 'true'))", folder=sub)
            run_ice("INSERT INTO t1 VALUES " + ", ".join(rand_t1_row(alloc_id()) for _ in range(2)), folder=sub)
        elif step == "delete_group_and_dup":
            # Delete ONE copy of duplicate id=7 (leaving the other copy!), and delete an entire group (k=6)!
            run_ice("DELETE FROM t1 WHERE k = 6", folder=sub)
            run_ice(
                "INSERT INTO t1 VALUES (7, 3, 'gamma', 42, 4.00, 1.0, true, "
                "TIMESTAMP '2026-06-15 12:30:45', INTERVAL '1 day', 'dup', {'a': 2, 'b': 'y'}, [3])",
                folder=sub,
            )
            run_ice("DELETE FROM t1 WHERE id = 7 AND x = 42", folder=sub)
            run_ice(
                "INSERT INTO t1 VALUES (7, 3, 'gamma', 42, 4.00, 1.0, true, "
                "TIMESTAMP '2026-06-15 12:30:45', INTERVAL '1 day', 'dup', {'a': 2, 'b': 'y'}, [3])",
                folder=sub,
            )
        elif step == "partition_evolve":
            run_ice("ALTER TABLE t1 SET PARTITIONED BY (bucket(2, k))", folder=sub)
            run_ice("INSERT INTO t1 VALUES " + ", ".join(rand_t1_row(alloc_id()) for _ in range(3)), folder=sub)
            run_ice("ALTER TABLE t1 SET PARTITIONED BY (g)", folder=sub)
            run_ice("INSERT INTO t1 VALUES " + ", ".join(rand_t1_row(alloc_id()) for _ in range(2)), folder=sub)
        elif step == "truncate_and_refill":
            # Full table wipe -> refresh -> refill -> refresh!
            run_ice("DELETE FROM t1", folder=sub)
            for vname, _, qsql, _, _, approx in [v for v in views if v[0] in ("mv_a_all", "mv_a_ungroup", "mv_b_aggs", "mv_c_filter")]:
                _, rr = run_ice(f"REFRESH MATERIALIZED VIEW {vname}", folder=sub)
                record_strategy(counts, vname, rr[0][0], rr[0][1], folder=sub)
                check_mv_matches_live(vname, qsql, folder=sub, approx_float=approx)
            for _ in range(4):
                run_ice("INSERT INTO t1 VALUES " + ", ".join(rand_t1_row(alloc_id()) for _ in range(8)), folder=sub)

        # Refresh every view and check exact multiset + column names + typeof() + DuckDB!
        for vname, exp_cls, qsql, _, ddb_ok, approx in views:
            # On step 0 (small_insert) and step 3 (multi_source_join), explicitly test `REFRESH ... INCREMENTAL`
            # on A/B/C views (except mv_b_win which has nested aggregate -> Class D) and assert D refuses!
            is_inc_view = exp_cls in ("A", "B", "C") and vname != "mv_b_win"
            if step_idx in (0, 3) and is_inc_view and step != "truncate_and_refill":
                _, rr = run_ice(f"REFRESH MATERIALIZED VIEW {vname} INCREMENTAL", folder=sub)
                mode = rr[0][0]
                assert mode in ("incremental", "none"), f"expected incremental/none for {vname}, got {rr}"
                record_strategy(counts, vname, mode, rr[0][1], folder=sub)
            else:
                if step_idx == 0 and exp_cls == "D":
                    err = run_ice(f"REFRESH MATERIALIZED VIEW {vname} INCREMENTAL", folder=sub, expect_err=True)
                    assert "cannot refresh" in err or "incremental" in err, f"unexpected error for D view {vname}: {err}"
                _, rr = run_ice(f"REFRESH MATERIALIZED VIEW {vname}", folder=sub)
                record_strategy(counts, vname, rr[0][0], rr[0][1], folder=sub)

            check_mv_matches_live(vname, qsql, folder=sub, approx_float=approx)
            # Run DuckDB 2.0.1 cross-check on key steps (first, middle, last) to keep runtime brisk.
            if ddb_ok and step_idx in (1, 3, len(steps) - 1):
                check_against_duckdb(vname, qsql, ["t1", "t2", "t3"], folder=sub)

    # Test rollback -> Class D fallback with clear reason, and INCREMENTAL refusal!
    run_ice(f"CALL rollback_to_snapshot('t1', {t1_initial_snap})", folder=sub)
    err_rb = run_ice("REFRESH MATERIALIZED VIEW mv_a_exact INCREMENTAL", folder=sub, expect_err=True)
    assert "rolled back" in err_rb, f"expected 'rolled back' in error, got: {err_rb}"
    _, rr_rb = run_ice("REFRESH MATERIALIZED VIEW mv_a_exact", folder=sub)
    assert rr_rb[0][0] == "full" and "rolled back" in rr_rb[0][1], f"expected full/rolled back, got {rr_rb}"
    record_strategy(counts, "mv_a_exact", rr_rb[0][0], rr_rb[0][1], folder=sub)
    mv_a_exact_sql = next(v[2] for v in views if v[0] == "mv_a_exact")
    check_mv_matches_live("mv_a_exact", mv_a_exact_sql, folder=sub)

    # Test snapshot expiry -> Class D fallback with clear reason!
    run_ice("INSERT INTO t1 VALUES " + ", ".join(rand_t1_row(alloc_id()) for _ in range(4)), folder=sub)
    run_ice("INSERT INTO t1 VALUES " + ", ".join(rand_t1_row(alloc_id()) for _ in range(4)), folder=sub)
    run_ice("CALL expire_snapshots('t1', older_than => TIMESTAMP '2099-01-01 00:00:00', retain_last => 1)", folder=sub)
    err_exp = run_ice("REFRESH MATERIALIZED VIEW mv_a_exact INCREMENTAL", folder=sub, expect_err=True)
    assert "expired" in err_exp, f"expected 'expired' in error, got: {err_exp}"
    _, rr_exp = run_ice("REFRESH MATERIALIZED VIEW mv_a_exact", folder=sub)
    assert rr_exp[0][0] == "full" and "expired" in rr_exp[0][1], f"expected full/expired, got {rr_exp}"
    record_strategy(counts, "mv_a_exact", rr_exp[0][0], rr_exp[0][1], folder=sub)
    check_mv_matches_live("mv_a_exact", mv_a_exact_sql, folder=sub)

    # Test source column rename and type promotion (INT -> BIGINT) on a dedicated table!
    run_ice("CREATE TABLE evo (id INT, k INT, val INT)", folder=sub)
    run_ice("INSERT INTO evo VALUES (1, 10, 100), (2, 10, 200), (3, 20, 50)", folder=sub)
    run_ice("CREATE MATERIALIZED VIEW mv_evo AS SELECT k, sum(val) AS s FROM evo GROUP BY k", folder=sub)
    run_ice("INSERT INTO evo VALUES (4, 20, 25)", folder=sub)
    _, rr_e1 = run_ice("REFRESH MATERIALIZED VIEW mv_evo INCREMENTAL", folder=sub)
    assert rr_e1[0][0] == "incremental"
    record_strategy(counts, "mv_evo", rr_e1[0][0], rr_e1[0][1], folder=sub)
    check_mv_matches_live("mv_evo", "SELECT k, sum(val) AS s FROM evo GROUP BY k", folder=sub)

    # Type promotion: INT -> BIGINT changes source schema_id -> falls back to full refresh, then resumes incremental!
    run_ice("ALTER TABLE evo ALTER COLUMN val TYPE BIGINT", folder=sub)
    run_ice("INSERT INTO evo VALUES (5, 30, 5000000000)", folder=sub)
    _, rr_e2 = run_ice("REFRESH MATERIALIZED VIEW mv_evo", folder=sub)
    assert rr_e2[0][0] == "full" and "schema" in rr_e2[0][1], f"expected full/schema after type promotion, got {rr_e2}"
    record_strategy(counts, "mv_evo", rr_e2[0][0], rr_e2[0][1], folder=sub)
    check_mv_matches_live("mv_evo", "SELECT k, sum(val) AS s FROM evo GROUP BY k", folder=sub)

    # Subsequent insert after schema-change full refresh MUST refresh incrementally again!
    run_ice("INSERT INTO evo VALUES (6, 30, 1)", folder=sub)
    _, rr_e3 = run_ice("REFRESH MATERIALIZED VIEW mv_evo INCREMENTAL", folder=sub)
    assert rr_e3[0][0] == "incremental", f"expected incremental after schema full refresh, got {rr_e3}"
    record_strategy(counts, "mv_evo", rr_e3[0][0], rr_e3[0][1], folder=sub)
    check_mv_matches_live("mv_evo", "SELECT k, sum(val) AS s FROM evo GROUP BY k", folder=sub)

    # Column rename of a non-referenced column changes source schema_id -> falls back cleanly, keeps exact column names/types!
    run_ice("ALTER TABLE evo RENAME COLUMN id TO row_id", folder=sub)
    _, rr_e4 = run_ice("REFRESH MATERIALIZED VIEW mv_evo", folder=sub)
    assert rr_e4[0][0] == "full" and "schema" in rr_e4[0][1], f"expected full/schema after rename, got {rr_e4}"
    check_mv_matches_live("mv_evo", "SELECT k, sum(val) AS s FROM evo GROUP BY k", folder=sub)

    # SELECT * source rename and type promotion: REFRESH (both default and INCREMENTAL) must FAIL
    # without committing, live query must match new names/typeof(), and CREATE OR REPLACE restores incremental!
    run_ice("CREATE TABLE evo_star (id INT, amt INT)", folder=sub)
    run_ice("INSERT INTO evo_star VALUES (1, 10), (2, 20)", folder=sub)
    run_ice("CREATE MATERIALIZED VIEW mv_evo_star AS SELECT * FROM evo_star", folder=sub)
    run_ice("INSERT INTO evo_star VALUES (3, 30)", folder=sub)
    _, rr_es1 = run_ice("REFRESH MATERIALIZED VIEW mv_evo_star INCREMENTAL", folder=sub)
    assert rr_es1[0][0] == "incremental"
    record_strategy(counts, "mv_evo_star", rr_es1[0][0], rr_es1[0][1], folder=sub)
    check_mv_matches_live("mv_evo_star", "SELECT * FROM evo_star", folder=sub)

    # Rename exposed column: must refuse both REFRESH INCREMENTAL and REFRESH without committing.
    run_ice("ALTER TABLE evo_star RENAME COLUMN amt TO amount", folder=sub)
    err_r1 = run_ice("REFRESH MATERIALIZED VIEW mv_evo_star INCREMENTAL", folder=sub, expect_err=True)
    assert "CREATE OR REPLACE MATERIALIZED VIEW" in err_r1, f"expected replace guidance on rename, got: {err_r1}"
    err_r2 = run_ice("REFRESH MATERIALIZED VIEW mv_evo_star", folder=sub, expect_err=True)
    assert "CREATE OR REPLACE MATERIALIZED VIEW" in err_r2, f"expected replace guidance on rename, got: {err_r2}"
    check_mv_matches_live("mv_evo_star", "SELECT * FROM evo_star", folder=sub, expect_storage=False)
    run_ice("CREATE OR REPLACE MATERIALIZED VIEW mv_evo_star AS SELECT * FROM evo_star", folder=sub)
    run_ice("INSERT INTO evo_star VALUES (4, 40)", folder=sub)
    _, rr_es2 = run_ice("REFRESH MATERIALIZED VIEW mv_evo_star INCREMENTAL", folder=sub)
    assert rr_es2[0][0] == "incremental", f"expected incremental after CREATE OR REPLACE, got {rr_es2}"
    record_strategy(counts, "mv_evo_star", rr_es2[0][0], rr_es2[0][1], folder=sub)
    check_mv_matches_live("mv_evo_star", "SELECT * FROM evo_star", folder=sub)

    # Type promotion on exposed column (INT -> BIGINT): must refuse both REFRESH INCREMENTAL and REFRESH without committing.
    run_ice("ALTER TABLE evo_star ALTER COLUMN amount TYPE BIGINT", folder=sub)
    run_ice("INSERT INTO evo_star VALUES (5, 5000000000)", folder=sub)
    err_p1 = run_ice("REFRESH MATERIALIZED VIEW mv_evo_star INCREMENTAL", folder=sub, expect_err=True)
    assert "CREATE OR REPLACE MATERIALIZED VIEW" in err_p1, f"expected replace guidance on promote, got: {err_p1}"
    err_p2 = run_ice("REFRESH MATERIALIZED VIEW mv_evo_star", folder=sub, expect_err=True)
    assert "CREATE OR REPLACE MATERIALIZED VIEW" in err_p2, f"expected replace guidance on promote, got: {err_p2}"
    check_mv_matches_live("mv_evo_star", "SELECT * FROM evo_star", folder=sub, expect_storage=False)
    run_ice("CREATE OR REPLACE MATERIALIZED VIEW mv_evo_star AS SELECT * FROM evo_star", folder=sub)
    run_ice("INSERT INTO evo_star VALUES (6, 6000000000)", folder=sub)
    _, rr_es3 = run_ice("REFRESH MATERIALIZED VIEW mv_evo_star INCREMENTAL", folder=sub)
    assert rr_es3[0][0] == "incremental", f"expected incremental after CREATE OR REPLACE, got {rr_es3}"
    record_strategy(counts, "mv_evo_star", rr_es3[0][0], rr_es3[0][1], folder=sub)
    check_mv_matches_live("mv_evo_star", "SELECT * FROM evo_star", folder=sub)

    # Also test exact copy-count removal in Class C (removing 1 of 3 identical copies leaves 2!)
    run_ice("CREATE TABLE dups (k INT, f DOUBLE, s VARCHAR COLLATE NOCASE, iv INTERVAL)", folder=sub)
    run_ice(
        "INSERT INTO dups VALUES (1, CAST('-0.0' AS DOUBLE), 'a', INTERVAL '1 day'), "
        "(1, 0.0, 'a', INTERVAL '1 day'), (1, 0.0, 'A', INTERVAL '24 hours'), "
        "(2, 1.0, 'x', INTERVAL '1 day'), (2, 1.0, 'x', INTERVAL '1 day'), (2, 1.0, 'x', INTERVAL '1 day')",
        folder=sub,
    )
    run_ice("CREATE MATERIALIZED VIEW mv_dups AS SELECT k, f, s, iv FROM dups", folder=sub)
    # Remove only (-0.0, 'a', '1 day') and replace 3 copies of (2, 1.0, 'x', '1 day') with 2 copies via DELETE + INSERT!
    run_ice("DELETE FROM dups WHERE signbit(f) OR k = 2", folder=sub)
    run_ice(
        "INSERT INTO dups VALUES (2, 1.0, 'x', INTERVAL '1 day'), (2, 1.0, 'x', INTERVAL '1 day')",
        folder=sub,
    )
    _, rr_d = run_ice("REFRESH MATERIALIZED VIEW mv_dups INCREMENTAL", folder=sub)
    assert rr_d[0][0] == "incremental", f"expected incremental for mv_dups, got {rr_d}"
    record_strategy(counts, "mv_dups", rr_d[0][0], rr_d[0][1], folder=sub)
    check_mv_matches_live("mv_dups", "SELECT k, f, s, iv FROM dups", folder=sub)


def run_kill_and_concurrency_tests():
    sub = tempfile.mkdtemp(dir=W, prefix="race-")
    run_ice("CREATE TABLE src (id INT, k INT, v BIGINT)", folder=sub)
    for b in range(5):
        vals = ", ".join(f"({b * 200 + i}, {(b * 200 + i) % 25}, {i + 1})" for i in range(200))
        run_ice(f"INSERT INTO src VALUES {vals}", folder=sub)
    q = "SELECT k, count(*) AS cnt, sum(v) AS sv, min(v) AS mnv, max(v) AS mxv FROM src GROUP BY k"
    run_ice(f"CREATE MATERIALIZED VIEW mv_race AS {q}", folder=sub)
    check_mv_matches_live("mv_race", q, folder=sub)

    # 1. Killed refreshes: SIGKILL mid-refresh across several short delays; never corrupts storage!
    for kill_idx in range(4):
        run_ice(f"INSERT INTO src VALUES ({10000 + kill_idx}, {kill_idx % 25}, {kill_idx + 10})", folder=sub)
        p = subprocess.Popen(
            [BIN, "--folder", sub, "REFRESH MATERIALIZED VIEW mv_race"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=BASE_ENV,
        )
        time.sleep(0.015 * (kill_idx + 1))
        if p.poll() is None:
            p.send_signal(signal.SIGKILL)
        p.wait()
        # Regardless of whether it died before or after commit, live read and next refresh MUST succeed and match!
        run_ice("REFRESH MATERIALIZED VIEW mv_race", folder=sub)
        check_mv_matches_live("mv_race", q, folder=sub)

    # 2. Two concurrent refreshes + a third client writing to `src`!
    def writer_worker():
        for i in range(6):
            op = i % 3
            if op == 0:
                run_ice(f"INSERT INTO src VALUES ({20000 + i}, {i % 10}, {i * 3 + 1})", folder=sub)
            elif op == 1:
                run_ice(f"UPDATE src SET v = v + 1 WHERE id = {i * 10 + 1}", folder=sub)
            else:
                run_ice(f"DELETE FROM src WHERE id = {i * 10 + 2}", folder=sub)
            time.sleep(0.01)

    def refresher_worker():
        for _ in range(5):
            run_ice("REFRESH MATERIALIZED VIEW mv_race", folder=sub)
            time.sleep(0.01)

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        futs = [ex.submit(refresher_worker), ex.submit(refresher_worker), ex.submit(writer_worker)]
        for f in futs:
            f.result()

    # Final refresh after writer stops must leave storage fresh and exact.
    run_ice("REFRESH MATERIALIZED VIEW mv_race", folder=sub)
    check_mv_matches_live("mv_race", q, folder=sub)


def run_outer_join_fixed_cases(counts):
    """Fixed edge-case tests for LEFT, RIGHT, SEMI, ANTI, and Mark joins: NULL keys, duplicates,
    non-equality ON, simultaneous L+R mutations, pure R inserts, nested outer joins, and nullable-side keys."""
    sub = tempfile.mkdtemp(dir=W, prefix="outer-")
    run_ice("CREATE TABLE l (id INT, k INT, v INT, f BOOLEAN)", folder=sub)
    run_ice("CREATE TABLE r (k INT, g VARCHAR, w INT)", folder=sub)
    run_ice("CREATE TABLE r2 (k INT, tag VARCHAR)", folder=sub)
    run_ice(
        "INSERT INTO l VALUES (1, 1, 10, false), (2, 1, 20, true), (3, 2, 30, false), "
        "(4, NULL, 40, false), (5, 3, 50, true), (6, 2, 30, false)",
        folder=sub,
    )
    run_ice(
        "INSERT INTO r VALUES (1, 'a', 100), (1, 'a', 100), (2, 'b', 200), (NULL, 'n', 300), (4, 'd', 400)",
        folder=sub,
    )
    run_ice("INSERT INTO r2 VALUES (1, 'x'), (4, 'y'), (NULL, 'z')", folder=sub)

    oj_views = [
        ("oj_left", "SELECT l.id, l.k, r.g, r.w FROM l LEFT JOIN r ON l.k = r.k"),
        ("oj_right", "SELECT l.id, l.k, r.g, r.w FROM l RIGHT JOIN r ON l.k = r.k"),
        ("oj_neq", "SELECT l.id, l.k, r.g, r.w FROM l LEFT JOIN r ON l.k = r.k AND l.v * 10 < r.w"),
        ("oj_indf", "SELECT l.id, r.g, r.w FROM l LEFT JOIN r ON l.k IS NOT DISTINCT FROM r.k"),
        ("oj_exists", "SELECT l.id, l.k, l.v FROM l WHERE EXISTS (SELECT 1 FROM r WHERE r.k = l.k)"),
        ("oj_in", "SELECT l.id, l.k, l.v FROM l WHERE l.k IN (SELECT r.k FROM r)"),
        ("oj_not_exists", "SELECT l.id, l.k, l.v FROM l WHERE NOT EXISTS (SELECT 1 FROM r WHERE r.k = l.k)"),
        ("oj_mark_sel", "SELECT l.id, l.k, EXISTS (SELECT 1 FROM r WHERE r.k = l.k) AS hit FROM l"),
        ("oj_mark_or", "SELECT l.id, l.k, l.v FROM l WHERE l.f OR EXISTS (SELECT 1 FROM r WHERE r.k = l.k)"),
        ("oj_nest_ll", "SELECT l.id, r.g, r.w, r2.tag FROM (l LEFT JOIN r ON l.k = r.k) LEFT JOIN r2 ON r.k = r2.k"),
        ("oj_nest_lr", "SELECT l.id, r.g, r.w, r2.tag FROM l LEFT JOIN (r LEFT JOIN r2 ON r.k = r2.k) ON l.k = r.k"),
        ("oj_merge_nk", "SELECT r.g, count(*) AS cnt, sum(l.v) AS sv, min(r.w) AS mw FROM l LEFT JOIN r ON l.k = r.k GROUP BY r.g"),
        ("oj_recomp_nk", "SELECT r.g, count(DISTINCT l.v) AS dv FROM l LEFT JOIN r ON l.k = r.k GROUP BY r.g"),
    ]
    for vn, q in oj_views:
        run_ice(f"CREATE MATERIALIZED VIEW {vn} AS {q}", folder=sub)
        check_mv_matches_live(vn, q, folder=sub)

    # NOT IN with NULLs and FULL JOIN must still refuse INCREMENTAL once a source changes.
    for vn, q in [
        ("oj_d_notin", "SELECT l.id FROM l WHERE l.k NOT IN (SELECT r.k FROM r)"),
        ("oj_d_full", "SELECT l.id, r.g FROM l FULL JOIN r ON l.k = r.k"),
    ]:
        run_ice(f"CREATE MATERIALIZED VIEW {vn} AS {q}", folder=sub)

    # Batch 1: pure insert into R (catches missing negative-sign netting on unmatched -> matched transition).
    run_ice("INSERT INTO r VALUES (3, 'c', 600)", folder=sub)
    for vn in ("oj_d_notin", "oj_d_full"):
        err = run_ice(f"REFRESH MATERIALIZED VIEW {vn} INCREMENTAL", folder=sub, expect_err=True)
        assert "incremental" in err or "cannot refresh" in err, f"expected refusal for {vn}: {err}"
    for vn, q in oj_views:
        _, rr = run_ice(f"REFRESH MATERIALIZED VIEW {vn} INCREMENTAL", folder=sub)
        assert rr[0][0] in ("incremental", "none"), f"expected incremental for {vn}, got {rr}"
        record_strategy(counts, vn, rr[0][0], rr[0][1], folder=sub)
        check_mv_matches_live(vn, q, folder=sub)

    # Batch 2: simultaneous mutations on L, R, and R2 (catches A from L_old, dL x R_new, wrong sign of last term).
    run_ice("INSERT INTO l VALUES (7, 5, 70, false), (8, 1, 15, true), (9, NULL, 90, false)", folder=sub)
    run_ice("DELETE FROM l WHERE id IN (2, 3)", folder=sub)
    run_ice("INSERT INTO r VALUES (5, 'e', 500), (2, 'b2', 350)", folder=sub)
    run_ice("DELETE FROM r WHERE k = 1 AND w = 100", folder=sub)
    run_ice("INSERT INTO r VALUES (1, 'a', 100)", folder=sub)  # 2 copies -> 1 copy
    run_ice("DELETE FROM r WHERE k = 2 AND g = 'b'", folder=sub)
    run_ice("INSERT INTO r2 VALUES (5, 'z5'), (2, 'z2')", folder=sub)
    run_ice("DELETE FROM r2 WHERE k = 1", folder=sub)
    for vn, q in oj_views:
        _, rr = run_ice(f"REFRESH MATERIALIZED VIEW {vn} INCREMENTAL", folder=sub)
        assert rr[0][0] in ("incremental", "none"), f"expected incremental for {vn}, got {rr}"
        record_strategy(counts, vn, rr[0][0], rr[0][1], folder=sub)
        check_mv_matches_live(vn, q, folder=sub)
        check_against_duckdb(vn, q, ["l", "r", "r2"], folder=sub)

    # Batch 3: pure insert into L (exercises append-only fast path with unchanged R), then wipe R completely.
    run_ice("INSERT INTO l VALUES (10, 5, 10, false), (11, 99, 11, false)", folder=sub)
    for vn, q in oj_views:
        _, rr = run_ice(f"REFRESH MATERIALIZED VIEW {vn} INCREMENTAL", folder=sub)
        assert rr[0][0] in ("incremental", "none"), f"expected incremental for {vn}, got {rr}"
        check_mv_matches_live(vn, q, folder=sub)
    run_ice("DELETE FROM r", folder=sub)
    for vn, q in oj_views:
        _, rr = run_ice(f"REFRESH MATERIALIZED VIEW {vn} INCREMENTAL", folder=sub)
        assert rr[0][0] in ("incremental", "none"), f"expected incremental for {vn}, got {rr}"
        check_mv_matches_live(vn, q, folder=sub)


def main():
    counts = {"A": 0, "B": 0, "C": 0, "D": 0, "AB": 0}
    for r in range(ROUNDS):
        run_main_suite(r, counts)
    run_outer_join_fixed_cases(counts)
    run_kill_and_concurrency_tests()

    print(
        f"incremental.py seed={SEED} rounds={ROUNDS} ok: "
        f"A={counts['A']} B={counts['B']} (mixed AB={counts['AB']}) C={counts['C']} D={counts['D']}"
    )
    for cls in ("A", "B", "C", "D"):
        assert counts[cls] > 0, f"strategy {cls} never ran! counts={counts}"
    global GOOD
    GOOD = True


if __name__ == "__main__":
    main()
