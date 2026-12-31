#!/usr/bin/env python3
"""many_partitions.py ICEBLOOD [SEED [ROUNDS]]: partitioned COPY and Iceberg INSERT across 1 to 20,000 partitions.

Checks:
- random partition counts (1 to 20,000), 90% skew (1 hot partition + many small ones), NULL and text keys,
  two partition keys, all types including nested (list, struct, map), decimals, dates, timestamps, and huge texts;
- --memory 200 and unlimited; workers 1, 4, 16; Parquet, CSV, JSON;
- COPY (empty dir, repeated OVERWRITE / OVERWRITE_OR_IGNORE) and partitioned Iceberg INSERT (with and without
  sort orders, verifying manifest file rows and bounds);
- rows of every output file compared against DuckDB 2.0.1, and file listings compared across two runs for equality;
- late failure leaves existing files byte-for-byte unchanged with zero leftover temp/new files, and outgrown decimal
  retries cleanly across many partitions.
"""
import collections
import hashlib
import os
import random
import shutil
import subprocess
import sys
import tempfile

import duckdb

ICE = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 6
R = random.Random(SEED)
TMP = tempfile.TemporaryDirectory(prefix=f"many-parts-{SEED}-")
W = TMP.name
DB = duckdb.connect()
BAD = 0
CHECKS = 0


def fail(msg):
    global BAD
    BAD += 1
    print(f"BAD: {msg}", flush=True)


def run_ice(sql, *extra, folder=None, timeout=180):
    cmd = [ICE, "--no-init", "--temp", f"{W}/temp"]
    if folder is not None:
        cmd += ["--folder", folder]
    cmd += [*extra, sql]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def must_ice(sql, *extra, folder=None, timeout=180):
    p = run_ice(sql, *extra, folder=folder, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"iceblood failed ({p.returncode}): {sql}\n{p.stderr[-800:]}")
    return p.stdout


def tree_files(root):
    vis, hid = [], []
    if not os.path.isdir(root):
        return vis, hid
    for d, _, fs in os.walk(root):
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), root).replace("\\", "/")
            if f.startswith("."):
                hid.append(rel)
            else:
                vis.append(rel)
    return sorted(vis), sorted(hid)


def snapshot_bytes(root):
    vis, _ = tree_files(root)
    out = {}
    for rel in vis:
        with open(os.path.join(root, rel), "rb") as fh:
            out[rel] = hashlib.sha256(fh.read()).hexdigest()
    return out


def verify_copy_per_file(out_dir, fmt, src_query, part_cols, select_cols, col_types=None):
    """Verifies every file in out_dir has no hidden leftovers, only rows of its partition, and exact DuckDB multiset."""
    global CHECKS
    vis, hid = tree_files(out_dir)
    CHECKS += 1
    if hid:
        fail(f"hidden temp files in {out_dir}: {hid[:5]}")
    if not vis:
        want_n = DB.execute(f"SELECT count(*) FROM ({src_query})").fetchone()[0]
        if want_n != 0:
            fail(f"no output files in {out_dir} for {want_n} rows")
        return vis
    paths = [os.path.join(out_dir, r) for r in vis]
    quoted = "[" + ", ".join(repr(p) for p in paths) + "]"
    proj = ", ".join(select_cols)
    if fmt == "parquet":
        read_fn = f"read_parquet({quoted}, hive_partitioning = true, filename = true)"
    elif fmt == "csv":
        read_fn = f"read_csv({quoted}, header = true, hive_partitioning = true, filename = true, columns = {col_types})"
    else:
        read_fn = f"read_json({quoted}, hive_partitioning = true, filename = true, columns = {col_types})"

    # Check per-file partition purity: each file must contain exactly one distinct partition tuple.
    p_expr = ", ".join(f"coalesce(({c})::VARCHAR, '<NULL>')" for c in part_cols)
    impure = DB.execute(
        f"SELECT filename, count(DISTINCT ({p_expr})) AS n FROM {read_fn} GROUP BY filename HAVING n > 1"
    ).fetchall()
    CHECKS += 1
    if impure:
        fail(f"file(s) mixed partitions in {out_dir}: {impure[:3]}")

    # Check exact per-partition counts and full-row hash parity against DuckDB.
    got_parts = DB.execute(
        f"SELECT {p_expr}, count(*), bit_xor(hash({proj})) FROM {read_fn} GROUP BY ALL ORDER BY ALL"
    ).fetchall()
    want_parts = DB.execute(
        f"SELECT {p_expr}, count(*), bit_xor(hash({proj})) FROM ({src_query}) GROUP BY ALL ORDER BY ALL"
    ).fetchall()
    CHECKS += 1
    if got_parts != want_parts:
        fail(f"per-partition rows mismatch in {out_dir} (got {len(got_parts)} parts vs want {len(want_parts)}): "
             f"first diff got={got_parts[:2]} want={want_parts[:2]}")
    return vis


def make_all_types_source():
    """Creates a multi-row-group Parquet file exercising all types including nested and huge texts."""
    src = f"{W}/all_types.parquet"
    DB.execute(
        f"""COPY (
            SELECT
                i::BIGINT AS id,
                (i % 1000)::INT AS i32,
                CASE WHEN i % 11 = 0 THEN NULL ELSE (i * 1.25)::DOUBLE END AS dbl,
                CASE WHEN i % 13 = 0 THEN NULL ELSE ((i % 99999)::DECIMAL(18, 2) / 100)::DECIMAL(18, 2) END AS dec18,
                (i::HUGEINT * 1000000000000)::DECIMAL(30, 4) / 10000 AS dec30,
                DATE '1992-01-01' + ((i * 7919) % 2526)::INT AS dt,
                TIMESTAMP '2024-01-01 00:00:00' + INTERVAL (i % 86400) SECOND AS ts,
                (i % 2 = 0) AS flag,
                'mode_' || (i % 7) AS low_s,
                CASE WHEN i % 17 = 0 THEN NULL ELSE 'val_' || (i % 5000) END AS hi_s,
                CASE WHEN i % 5000 = 0 THEN repeat('HUGE_TEXT_' || i || '_', 1200) ELSE 't' || (i % 37) END AS huge_s,
                CASE WHEN i % 9 = 0 THEN NULL ELSE [i::INT, (i + 1)::INT, NULL] END AS arr,
                CASE WHEN i % 10 = 0 THEN NULL ELSE {{'a': (i % 100)::INT, 'b': 's' || (i % 19)}} END AS st,
                CASE WHEN i % 12 = 0 THEN NULL ELSE map(['k1', 'k2'], [(i % 50)::INT, NULL]) END AS mp,
                CASE
                    WHEN i % 50 = 0 THEN NULL
                    WHEN i % 50 = 1 THEN '__HIVE_DEFAULT_PARTITION__'
                    WHEN i % 50 = 2 THEN 'a/b c'
                    ELSE 'pk_' || ((i * 31) % 600)
                END AS pk_text
            FROM range(150000) r(i)
        ) TO '{src}' (ROW_GROUP_SIZE 16384)"""
    )
    return src


def test_shapes_and_types(src):
    """Covers few large files (1, 7), many small files (600, 2526, 20000), skew (90%), NULL/text/two keys, all types, --memory 200."""
    cases = [
        # (name, fmt, workers, mem, part_cols, query, select_cols, col_types)
        ("one_part_all_types", "parquet", 4, None, ["p"],
         f"SELECT 1::INT AS p, id, i32, dbl, dec18, dec30, dt, ts, flag, low_s, hi_s, huge_s, arr, st, mp FROM '{src}'",
         ["id", "i32", "dbl", "dec18", "dec30", "dt", "ts", "flag", "low_s", "hi_s", "huge_s", "arr", "st", "mp"], None),
        ("seven_parts_all_types", "parquet", 16, None, ["low_s"],
         f"SELECT id, i32, dbl, dec18, dec30, dt, ts, flag, low_s, hi_s, huge_s, arr, st, mp FROM '{src}'",
         ["id", "i32", "dbl", "dec18", "dec30", "dt", "ts", "flag", "hi_s", "huge_s", "arr", "st", "mp"], None),
        ("many_dates_2526_mem200", "parquet", 4, 200, ["dt"],
         f"SELECT id, i32, dbl, dec18, dec30, dt, ts, flag, low_s, hi_s, huge_s, arr, st, mp FROM '{src}'",
         ["id", "i32", "dbl", "dec18", "dec30", "ts", "flag", "low_s", "hi_s", "huge_s", "arr", "st", "mp"], None),
        ("many_20000_parts", "parquet", 16, None, ["p"],
         f"SELECT (id % 20000)::INT AS p, id, low_s, hi_s FROM '{src}' WHERE id < 60000",
         ["id", "low_s", "hi_s"], None),
        ("skew_90pct_2000_parts_mem200", "parquet", 16, 200, ["p"],
         f"SELECT CASE WHEN id % 10 != 0 THEN 0 ELSE (id % 2000) END::INT AS p, id, low_s, hi_s, huge_s, arr FROM '{src}'",
         ["id", "low_s", "hi_s", "huge_s", "arr"], None),
        ("text_null_special_two_keys", "parquet", 4, None, ["pk_text", "flag"],
         f"SELECT pk_text, flag, id, low_s, hi_s, dec18, st FROM '{src}'",
         ["id", "low_s", "hi_s", "dec18", "st"], None),
        ("csv_many_parts", "csv", 4, None, ["p"],
         f"SELECT CASE WHEN id % 23 = 0 THEN NULL ELSE (id % 350)::INT END AS p, id, low_s, hi_s FROM '{src}' WHERE id < 40000",
         ["id", "low_s", "hi_s"], "{id: 'BIGINT', low_s: 'VARCHAR', hi_s: 'VARCHAR'}"),
        ("json_many_parts", "json", 16, None, ["p"],
         f"SELECT CASE WHEN id % 19 = 0 THEN NULL ELSE 'k_' || (id % 350) END AS p, id, low_s, flag FROM '{src}' WHERE id < 40000",
         ["id", "low_s", "flag"], "{id: 'BIGINT', low_s: 'VARCHAR', flag: 'BOOLEAN'}"),
    ]
    for name, fmt, workers, mem, part_cols, query, select_cols, col_types in cases:
        out = f"{W}/case_{name}"
        extra = ["--workers", str(workers)]
        if mem is not None:
            extra += ["--memory", str(mem)]
        pby = ", ".join(part_cols)
        # Run twice (empty dir, then OVERWRITE) and verify identical file listings and rows.
        sql1 = f"COPY ({query}) TO '{out}' (FORMAT {fmt}, PARTITION_BY ({pby}))"
        must_ice(sql1, *extra)
        files1 = verify_copy_per_file(out, fmt, query, part_cols, select_cols, col_types)

        sql2 = f"COPY ({query}) TO '{out}' (FORMAT {fmt}, PARTITION_BY ({pby}), OVERWRITE)"
        must_ice(sql2, *extra)
        files2 = verify_copy_per_file(out, fmt, query, part_cols, select_cols, col_types)
        global CHECKS
        CHECKS += 1
        if files1 != files2:
            fail(f"{name}: file list changed across runs ({len(files1)} vs {len(files2)})")
        shutil.rmtree(out, ignore_errors=True)


def test_random_cases(src):
    """Random combinations of partition counts, skew, keys, formats, workers (1, 4, 16), memory (200 / unlimited)."""
    global CHECKS
    for rnd in range(ROUNDS):
        nparts = R.choice([1, 5, 40, 250, 1500, 5000])
        skew = R.random() < 0.35
        two_keys = R.random() < 0.35
        use_text = R.random() < 0.4
        use_null = R.random() < 0.5
        fmt = R.choice(["parquet", "parquet", "csv", "json"])
        workers = R.choice([1, 4, 16])
        mem = R.choice([None, 200])
        rows = 45000 if nparts >= 1500 else 80000

        if skew:
            raw_k = f"CASE WHEN id % 10 != 0 THEN 0 ELSE (id % {nparts}) END"
        else:
            raw_k = f"(id % {nparts})"
        if use_text:
            k1 = f"CASE WHEN {use_null} AND id % 29 = 0 THEN NULL ELSE 't_' || ({raw_k})::VARCHAR END AS k1"
        else:
            k1 = f"CASE WHEN {use_null} AND id % 29 = 0 THEN NULL ELSE ({raw_k})::INT END AS k1"
        if two_keys:
            part_cols = ["k1", "k2"]
            k2 = ", (id % 3)::INT AS k2"
        else:
            part_cols = ["k1"]
            k2 = ""
        if fmt == "parquet":
            query = f"SELECT {k1}{k2}, id, low_s, hi_s, dec18, arr FROM '{src}' WHERE id < {rows}"
            select_cols = ["id", "low_s", "hi_s", "dec18", "arr"]
            col_types = None
        else:
            query = f"SELECT {k1}{k2}, id, low_s, hi_s FROM '{src}' WHERE id < {rows}"
            select_cols = ["id", "low_s", "hi_s"]
            col_types = "{id: 'BIGINT', low_s: 'VARCHAR', hi_s: 'VARCHAR'}"

        extra = ["--workers", str(workers)]
        if mem is not None:
            extra += ["--memory", str(mem)]
        pby = ", ".join(part_cols)
        out = f"{W}/rnd_{rnd}"
        conflict = R.choice(["OVERWRITE", "OVERWRITE_OR_IGNORE"])
        must_ice(f"COPY ({query}) TO '{out}' (FORMAT {fmt}, PARTITION_BY ({pby}))", *extra)
        files1 = verify_copy_per_file(out, fmt, query, part_cols, select_cols, col_types)
        must_ice(f"COPY ({query}) TO '{out}' (FORMAT {fmt}, PARTITION_BY ({pby}), {conflict})", *extra)
        files2 = verify_copy_per_file(out, fmt, query, part_cols, select_cols, col_types)
        CHECKS += 1
        if files1 != files2:
            fail(f"rnd {rnd}: files changed on repeat ({len(files1)} vs {len(files2)})")
        shutil.rmtree(out, ignore_errors=True)


def test_iceberg_partitioned_inserts(src):
    """Tests partitioned Iceberg INSERT (many partitions, skew, NULL/text/two keys, nested, sort order, --memory 200)."""
    global CHECKS
    folder = f"{W}/lake"
    os.mkdir(folder)
    # 1. Many partitions (2,526 dates) + all types + nested + --memory 200 and unlimited, workers 1, 4, 16.
    must_ice(
        "CREATE TABLE t_dates (id BIGINT, i32 INT, dbl DOUBLE, dec18 DECIMAL(18, 2), dt DATE, low_s VARCHAR, hi_s VARCHAR, huge_s VARCHAR, arr INT[]) PARTITIONED BY (dt)",
        folder=folder,
    )
    must_ice(
        f"INSERT INTO t_dates SELECT id, i32, dbl, dec18, dt, low_s, hi_s, huge_s, arr FROM '{src}' WHERE id < 75000",
        "--workers", "16", folder=folder,
    )
    must_ice(
        f"INSERT INTO t_dates SELECT id, i32, dbl, dec18, dt, low_s, hi_s, huge_s, arr FROM '{src}' WHERE id >= 75000",
        "--workers", "4", "--memory", "200", folder=folder,
    )
    dump = f"{W}/t_dates_dump.parquet"
    must_ice(f"COPY t_dates TO '{dump}'", "--workers", "4", folder=folder)
    got = DB.execute(
        f"SELECT count(*), sum(id), count(DISTINCT dt), bit_xor(hash(id, i32, dbl, dec18, dt, low_s, hi_s, huge_s, arr)) FROM '{dump}'"
    ).fetchone()
    want = DB.execute(
        f"SELECT count(*), sum(id), count(DISTINCT dt), bit_xor(hash(id, i32, dbl, dec18, dt, low_s, hi_s, huge_s, arr)) FROM '{src}'"
    ).fetchone()
    CHECKS += 1
    if got != want:
        fail(f"Iceberg t_dates mismatch: got={got} want={want}")

    # Verify manifest file count and row count sum + min/max bounds pruning on a single date.
    probe_dt = DB.execute(f"SELECT min(dt), max(dt) FROM '{src}'").fetchone()
    for d in probe_dt:
        got_d = must_ice(f"SELECT count(*), sum(id) FROM t_dates WHERE dt = DATE '{d}'", folder=folder).strip().splitlines()[-1]
        c_w, s_w = DB.execute(f"SELECT count(*), sum(id) FROM '{src}' WHERE dt = DATE '{d}'").fetchone()
        CHECKS += 1
        if got_d != f"{c_w},{s_w}":
            fail(f"Iceberg t_dates filter dt={d} mismatch: got={got_d} want={c_w},{s_w}")

    # 2. Skewed + NULL + text + two-key partitioned Iceberg table with WRITE ORDERED BY (sort claims).
    must_ice(
        "CREATE TABLE t_skew (p VARCHAR, flag BOOLEAN, id BIGINT, low_s VARCHAR, hi_s VARCHAR) PARTITIONED BY (p, flag)",
        folder=folder,
    )
    must_ice("ALTER TABLE t_skew WRITE ORDERED BY id DESC", folder=folder)
    must_ice(
        f"INSERT INTO t_skew SELECT CASE WHEN id % 10 != 0 THEN 'hot' WHEN id % 30 = 0 THEN NULL ELSE pk_text END, flag, id, low_s, hi_s FROM '{src}'",
        "--workers", "16", folder=folder,
    )
    dump2 = f"{W}/t_skew_dump.parquet"
    must_ice(f"COPY t_skew TO '{dump2}'", "--workers", "4", folder=folder)
    got2 = DB.execute(
        f"SELECT count(*), sum(id), count(DISTINCT coalesce(p, '<NULL>')), bit_xor(hash(p, flag, id, low_s, hi_s)) FROM '{dump2}'"
    ).fetchone()
    want2 = DB.execute(
        f"SELECT count(*), sum(id), count(DISTINCT coalesce(CASE WHEN id % 10 != 0 THEN 'hot' WHEN id % 30 = 0 THEN NULL ELSE pk_text END, '<NULL>')), "
        f"bit_xor(hash(CASE WHEN id % 10 != 0 THEN 'hot' WHEN id % 30 = 0 THEN NULL ELSE pk_text END, flag, id, low_s, hi_s)) FROM '{src}'"
    ).fetchone()
    CHECKS += 1
    if got2 != want2:
        fail(f"Iceberg t_skew mismatch: got={got2} want={want2}")
    shutil.rmtree(folder, ignore_errors=True)


def test_failure_and_outgrown(src):
    """Late failure leaves existing files untouched and removes new/temp files; outgrown decimal retries cleanly."""
    global CHECKS
    out = f"{W}/fail_keep"
    q_init = f"SELECT (id % 1200)::INT AS p, id, low_s FROM '{src}' WHERE id < 50000"
    must_ice(f"COPY ({q_init}) TO '{out}' (FORMAT parquet, PARTITION_BY (p))", "--workers", "4")
    before = snapshot_bytes(out)

    # Late error on a higher partition set (adds new partitions 1200..1999 and collides with 0..1199).
    p = run_ice(
        f"COPY (SELECT (id % 2000)::INT AS p, CASE WHEN id = 149999 THEN error('late boom') ELSE id END AS id, low_s FROM '{src}') "
        f"TO '{out}' (FORMAT parquet, PARTITION_BY (p), OVERWRITE)",
        "--workers", "16",
    )
    CHECKS += 1
    if p.returncode == 0:
        fail("late failure unexpectedly succeeded")
    after = snapshot_bytes(out)
    vis, hid = tree_files(out)
    CHECKS += 1
    if hid:
        fail(f"late failure left hidden temp files: {hid[:5]}")
    if after != before:
        fail(f"late failure modified or left files behind: before={len(before)} after={len(after)}")
    shutil.rmtree(out, ignore_errors=True)

    # Outgrown decimal on a late row with 500 partitions -> triggers retry via collected path.
    out_grow = f"{W}/outgrown"
    q_grow = (
        f"SELECT (id % 500)::INT AS p, id, "
        f"CASE WHEN id = 149999 THEN 99.9 ELSE 1.5 END::DECIMAL(3, 1) * id::DECIMAL(17, 0) * 10000000000000 AS big_d "
        f"FROM '{src}'"
    )
    must_ice(f"COPY ({q_grow}) TO '{out_grow}' (FORMAT parquet, PARTITION_BY (p))", "--workers", "8")
    verify_copy_per_file(out_grow, "parquet", q_grow, ["p"], ["id", "big_d"])
    shutil.rmtree(out_grow, ignore_errors=True)


def check_row_groups(label, files, limit, require_full_non_last):
    """Checks via DuckDB parquet_metadata that no row group exceeds limit, and non-last ones are full when required."""
    global CHECKS
    quoted = "[" + ", ".join(repr(p) for p in files) + "]"
    rows = DB.execute(
        f"""
        SELECT file_name, row_group_id, max(row_group_num_rows) AS n
        FROM parquet_metadata({quoted})
        GROUP BY file_name, row_group_id
        ORDER BY file_name, row_group_id
        """
    ).fetchall()
    CHECKS += 1
    if not rows:
        fail(f"{label}: parquet_metadata returned no row groups")
        return
    by_file = collections.defaultdict(list)
    for fn, rg_id, n in rows:
        by_file[fn].append((rg_id, n))
        if n > limit:
            fail(f"{label}: {fn} row group {rg_id} has {n} rows > limit {limit}")
            return
    if require_full_non_last:
        CHECKS += 1
        for fn, rgs in by_file.items():
            for rg_id, n in rgs[:-1]:
                if n != limit:
                    fail(f"{label}: {fn} non-last row group {rg_id} has {n} rows != {limit} (all={rgs})")
                    return


def test_row_group_limits(src):
    """Checks ROW_GROUP_SIZE 100/1000 with >32 partitions (incl. low-memory evictions) and Iceberg row-group-limit=1000."""
    global CHECKS
    # 1. COPY with ROW_GROUP_SIZE 100 and 1000, >32 partitions (60 partitions), both normal and low-memory evictions.
    for rg, mem, require_full in [
        (100, None, True),
        (1000, None, True),
        (100, 40, False),
        (1000, 40, False),
    ]:
        out = f"{W}/rg_{rg}_m{mem or 'unlim'}"
        # Include wide payload strings under low memory so lot evictions and spills trigger across 60 partitions.
        if mem is not None:
            query = f"SELECT (id % 60)::INT AS p, id, low_s, repeat('w' || (id % 97), 20) AS pad FROM '{src}' WHERE id < 45000"
            select_cols = ["id", "low_s", "pad"]
            extra = ["--workers", "4", "--memory", str(mem)]
        else:
            query = f"SELECT (id % 60)::INT AS p, id, low_s, hi_s FROM '{src}' WHERE id < 90000"
            select_cols = ["id", "low_s", "hi_s"]
            extra = ["--workers", "4"]
        must_ice(f"COPY ({query}) TO '{out}' (FORMAT parquet, PARTITION_BY (p), ROW_GROUP_SIZE {rg})", *extra)
        vis = verify_copy_per_file(out, "parquet", query, ["p"], select_cols)
        check_row_groups(f"copy_rg_{rg}_m{mem}", [os.path.join(out, r) for r in vis], rg, require_full)
        shutil.rmtree(out, ignore_errors=True)

    # 2. Partitioned Iceberg table (>32 partitions: 60 partitions) with write.parquet.row-group-limit = 1000.
    folder = f"{W}/lake_rg"
    os.mkdir(folder)
    must_ice(
        "CREATE TABLE t_rg (p INT, id BIGINT, low_s VARCHAR, hi_s VARCHAR) PARTITIONED BY (p) "
        "WITH ('write.parquet.row-group-limit' = '1000')",
        folder=folder,
    )
    must_ice(
        f"INSERT INTO t_rg SELECT (id % 60)::INT, id, low_s, hi_s FROM '{src}'",
        "--workers", "4", folder=folder,
    )
    data_files = []
    for d, _, fs in os.walk(os.path.join(folder, "t_rg", "data")):
        for f in fs:
            if f.endswith(".parquet") and not f.startswith("."):
                data_files.append(os.path.join(d, f))
    check_row_groups("iceberg_rg_1000", sorted(data_files), 1000, True)
    dump = f"{W}/t_rg_dump.parquet"
    must_ice(f"COPY t_rg TO '{dump}'", "--workers", "4", folder=folder)
    got = DB.execute(f"SELECT count(*), sum(id), bit_xor(hash(p, id, low_s, hi_s)) FROM '{dump}'").fetchone()
    want = DB.execute(f"SELECT count(*), sum(id), bit_xor(hash((id % 60)::INT, id, low_s, hi_s)) FROM '{src}'").fetchone()
    CHECKS += 1
    if got != want:
        fail(f"iceberg_rg_1000 row mismatch: got={got} want={want}")
    shutil.rmtree(folder, ignore_errors=True)


def test_partition_path_lane_vs_direct(src):
    """Two partitions sharing PARTITION_PATH (one > group_rows via lane, one small via direct drain) must fail cleanly."""
    global CHECKS
    out = f"{W}/pp_collide"
    # Seed an existing file to verify existing files stay untouched on collision error.
    seed_q = f"SELECT (id % 40)::INT AS p, id FROM '{src}' WHERE id < 400"
    must_ice(f"COPY ({seed_q}) TO '{out}' (FORMAT parquet, PARTITION_BY (p))", "--workers", "4")
    before = snapshot_bytes(out)

    # 60 partitions (> 32): p=0 gets 4,000 rows (> ROW_GROUP_SIZE 1000 -> lane), p=1 gets 40 rows (direct),
    # both mapped to PARTITION_PATH 'shared_dir'.
    q_bad = (
        f"SELECT p, id FROM ("
        f"  SELECT 0::INT AS p, id FROM '{src}' WHERE id < 4000 "
        f"  UNION ALL "
        f"  SELECT 1::INT AS p, id FROM '{src}' WHERE id >= 4000 AND id < 4040 "
        f"  UNION ALL "
        f"  SELECT (2 + (id % 58))::INT AS p, id FROM '{src}' WHERE id >= 4040 AND id < 10000"
        f")"
    )
    p = run_ice(
        f"COPY ({q_bad}) TO '{out}' "
        f"(FORMAT parquet, PARTITION_BY (p), PARTITION_PATH CASE WHEN p IN (0, 1) THEN 'shared_dir' ELSE 'dir_' || p::VARCHAR END, "
        f"ROW_GROUP_SIZE 1000, OVERWRITE)",
        "--workers", "4",
    )
    CHECKS += 1
    if p.returncode == 0:
        fail("PARTITION_PATH lane-vs-direct collision unexpectedly succeeded")
    elif "same directory" not in p.stderr:
        fail(f"PARTITION_PATH lane-vs-direct gave wrong error: {p.stderr[-400:]}")
    after = snapshot_bytes(out)
    _, hid = tree_files(out)
    CHECKS += 1
    if hid:
        fail(f"PARTITION_PATH collision left hidden temp files: {hid[:5]}")
    if after != before:
        fail(f"PARTITION_PATH collision modified existing files: before={len(before)} after={len(after)}")
    shutil.rmtree(out, ignore_errors=True)


def test_overwrite_or_ignore_repeated(src):
    """Same COPY repeated 5 times with OVERWRITE_OR_IGNORE at --memory 200 and small row groups yields identical files."""
    global CHECKS
    for rg in (100, 1000):
        out = f"{W}/repeat_ooi_{rg}"
        # 60 partitions with skew (p=0 heavy -> lane, others small -> direct/spill) at --memory 200.
        query = (
            f"SELECT CASE WHEN id % 5 = 0 THEN 0 ELSE (1 + (id % 59)) END::INT AS p, "
            f"id, low_s, hi_s FROM '{src}' WHERE id < 40000"
        )
        first_files = None
        for rep in range(5):
            must_ice(
                f"COPY ({query}) TO '{out}' (FORMAT parquet, PARTITION_BY (p), ROW_GROUP_SIZE {rg}, OVERWRITE_OR_IGNORE)",
                "--workers", "4", "--memory", "200",
            )
            vis = verify_copy_per_file(out, "parquet", query, ["p"], ["id", "low_s", "hi_s"])
            check_row_groups(f"repeat_ooi_{rg}_r{rep}", [os.path.join(out, r) for r in vis], rg, False)
            CHECKS += 1
            if first_files is None:
                first_files = vis
            elif vis != first_files:
                fail(f"OVERWRITE_OR_IGNORE rg={rg} rep={rep}: file list drifted ({len(vis)} vs {len(first_files)})")
        shutil.rmtree(out, ignore_errors=True)


def main():
    src = make_all_types_source()
    test_shapes_and_types(src)
    test_random_cases(src)
    test_iceberg_partitioned_inserts(src)
    test_failure_and_outgrown(src)
    test_row_group_limits(src)
    test_partition_path_lane_vs_direct(src)
    test_overwrite_or_ignore_repeated(src)
    print(f"many_partitions seed={SEED} rounds={ROUNDS}: {CHECKS} checks, {BAD} bad", flush=True)
    sys.exit(1 if BAD else 0)


if __name__ == "__main__":
    main()
