"""Tests Parquet column chunk reuse in UPDATE and binpack rewrite_data_files.
chunk_reuse.py ICEBLOOD [SEED [ROUNDS]] [--main MAIN_BIN].

Creates random tables across types (including nested beside flat), nulls, NaNs, long UTF-8/binary
strings, codecs, Parquet options, multiple files, deletes, partitions, format v2/v3, evolved
schemas (promoted, added, dropped, renamed columns), CHECK constraints, and generated columns.
Runs whole-table and partly proven UPDATEs and rewrite_data_files compactions, verifying:
- Exact row equality with DuckDB (including NaNs and v3 _row_id preservation)
- Every output Parquet file readable by PyArrow
- EXPLAIN ANALYZE reports `"N column chunks reused"` with N > 0
- Exact Iceberg manifest metrics match a build of main when --main MAIN_BIN is passed
- Corrupt/truncated source column chunks fail instead of being copied blindly
- Random values, UUIDs and sequence numbers don't repeat between row groups.
"""
import atexit, csv, io, os, random, re, shutil, subprocess, sys, tempfile
import duckdb, pyarrow.parquet as pq
from pyiceberg.table import StaticTable


def parse_args():
    args = sys.argv[1:]
    main_bin = None
    pos = []
    i = 0
    while i < len(args):
        if args[i] == "--main" and i + 1 < len(args):
            main_bin = args[i + 1]
            i += 2
        else:
            pos.append(args[i])
            i += 1
    if not pos:
        print("usage: chunk_reuse.py ICEBLOOD [SEED [ROUNDS]] [--main MAIN_BIN]", file=sys.stderr)
        sys.exit(2)
    ice_bin = pos[0]
    seed = int(pos[1]) if len(pos) > 1 else 1
    rounds = int(pos[2]) if len(pos) > 2 else 6
    return ice_bin, seed, rounds, main_bin


ICE_BIN, SEED, ROUNDS, MAIN_BIN = parse_args()
R = random.Random(SEED)
W = tempfile.mkdtemp(prefix=f"chunk-reuse-{SEED}-")
good = False
atexit.register(lambda: shutil.rmtree(W) if good else print("kept in", W, file=sys.stderr))

REUSE_RE = re.compile(r"([\d,]+)\s+column chunks reused")


def run_ice(bin_path, folder, sql, extra=()):
    r = subprocess.run([bin_path, "--folder", folder, *extra, sql], capture_output=True, text=True)
    if r.returncode != 0:
        return ("ERR", (r.stderr + "\n" + r.stdout).strip())
    rows = [l for l in csv.reader(io.StringIO(r.stdout)) if not l or not l[0].startswith("time_us")]
    return ("OK", rows[1:] if rows else [], r.stdout)


def parse_reused(stdout_text):
    total = 0
    for m in REUSE_RE.finditer(stdout_text):
        total += int(m.group(1).replace(",", ""))
    return total


def current_metadata(folder, table):
    v = int(open(f"{folder}/{table}/metadata/version-hint.text").read().strip())
    return f"{folder}/{table}/metadata/v{v}.metadata.json"


def check_pyarrow_files(folder, table):
    st = StaticTable.from_metadata(current_metadata(folder, table))
    snap = st.current_snapshot()
    if snap is None:
        return 0
    paths = []
    for m in snap.manifests(st.io):
        for entry in m.fetch_manifest_entry(st.io):
            if entry.data_file.content.name == "DATA":
                p = entry.data_file.file_path
                if p.startswith("file://"):
                    p = p[7:]
                paths.append(p)
    for p in paths:
        pf = pq.ParquetFile(p)
        tbl = pf.read()
        assert tbl.num_rows == pf.metadata.num_rows, (p, tbl.num_rows, pf.metadata.num_rows)
        for rg in range(pf.metadata.num_row_groups):
            rgm = pf.metadata.row_group(rg)
            for c in range(rgm.num_columns):
                cm = rgm.column(c)
                assert cm.total_compressed_size > 0, (p, rg, c)
    return len(paths)


def snapshot_metrics(folder, table):
    """Aggregate Iceberg manifest metrics over all live DATA files of `table`."""
    st = StaticTable.from_metadata(current_metadata(folder, table))
    snap = st.current_snapshot()
    if snap is None:
        return {"rows": 0, "files": 0}
    rows = 0
    files = 0
    values = {}
    nulls = {}
    nans = {}
    lows = {}
    highs = {}
    # Map field_id -> Iceberg primitive type name for typed bound comparison
    field_types = {f.field_id: str(f.field_type) for f in st.schema().fields}
    entries = []
    for m in snap.manifests(st.io):
        for entry in m.fetch_manifest_entry(st.io):
            if entry.data_file.content.name == "DATA":
                entries.append(entry.data_file)
    for df in entries:
        files += 1
        rows += df.record_count
        for k, v in (df.value_counts or {}).items():
            values[k] = values.get(k, 0) + v
        for k, v in (df.null_value_counts or {}).items():
            nulls[k] = nulls.get(k, 0) + v
        for k, v in (df.nan_value_counts or {}).items():
            nans[k] = nans.get(k, 0) + v
        for k, v in (df.lower_bounds or {}).items():
            lows.setdefault(k, []).append(v)
        for k, v in (df.upper_bounds or {}).items():
            highs.setdefault(k, []).append(v)
    return {
        "rows": rows,
        "files": files,
        "values": values,
        "nulls": nulls,
        "nans": nans,
        "lows": {k: sorted(v) for k, v in lows.items()},
        "highs": {k: sorted(v) for k, v in highs.items()},
        "field_types": field_types,
        "per_file": [
            {
                "rows": df.record_count,
                "values": dict(df.value_counts or {}),
                "nulls": dict(df.null_value_counts or {}),
                "nans": dict(df.nan_value_counts or {}),
                "lows": dict(df.lower_bounds or {}),
                "highs": dict(df.upper_bounds or {}),
            }
            for df in entries
        ],
    }


def compare_manifests(folder_new, folder_main, table, label):
    a = snapshot_metrics(folder_new, table)
    b = snapshot_metrics(folder_main, table)
    assert a["rows"] == b["rows"], f"{label}: rows {a['rows']} != {b['rows']}"
    assert a["values"] == b["values"], f"{label}: value_counts {a['values']} != {b['values']}"
    assert a["nulls"] == b["nulls"], f"{label}: null_value_counts {a['nulls']} != {b['nulls']}"
    assert a["nans"] == b["nans"], f"{label}: nan_value_counts {a['nans']} != {b['nans']}"
    # When both produce the same file layout (same row counts per file), compare exact lower/upper bounds per file.
    if [f["rows"] for f in a["per_file"]] == [f["rows"] for f in b["per_file"]]:
        for idx, (fa, fb) in enumerate(zip(a["per_file"], b["per_file"])):
            assert fa["values"] == fb["values"], f"{label} file {idx}: values {fa['values']} != {fb['values']}"
            assert fa["nulls"] == fb["nulls"], f"{label} file {idx}: nulls {fa['nulls']} != {fb['nulls']}"
            assert fa["nans"] == fb["nans"], f"{label} file {idx}: nans {fa['nans']} != {fb['nans']}"
            assert fa["lows"] == fb["lows"], f"{label} file {idx}: lows {fa['lows']} != {fb['lows']}"
            assert fa["highs"] == fb["highs"], f"{label} file {idx}: highs {fa['highs']} != {fb['highs']}"
    else:
        assert set(a["lows"].keys()) == set(b["lows"].keys()), f"{label}: low keys mismatch"
        assert set(a["highs"].keys()) == set(b["highs"].keys()), f"{label}: high keys mismatch"


def norm_rows(con_duck, folder, table, cols):
    # Compare all rows canonically (with NaN handled explicitly as string 'NaN', floats formatted stably).
    exprs = []
    for name, typ in cols:
        if typ in ("FLOAT", "DOUBLE"):
            exprs.append(f"case when {name} is null then 'NULL' when isnan({name}) then 'NaN' else cast({name} as varchar) end")
        elif typ == "VARBINARY":
            exprs.append(f"coalesce(hex({name}), 'NULL')")
        else:
            exprs.append(f"coalesce(cast({name} as varchar), 'NULL')")
    q = f"select {', '.join(exprs)} from {table} order by all"
    res = run_ice(ICE_BIN, folder, q)
    assert res[0] == "OK", (q, res)
    got = res[1]
    want = [[str(v) for v in row] for row in con_duck.execute(q).fetchall()]
    assert got == want, f"row mismatch on {table}: got {len(got)} rows vs {len(want)} rows; diff sample: {got[:3]} vs {want[:3]}"


def rand_str(r, allow_long=True):
    if r.random() < 0.15:
        return "NULL"
    kind = r.random()
    if allow_long and kind < 0.25:
        # > 64 bytes ASCII + multi-byte UTF-8 to exercise bound truncation
        prefix = r.choice(["alpha_", "beta_", "gamma_", "zeta_"])
        body = "".join(r.choice(["a", "b", "c", "é", "π", "🚀"]) for _ in range(r.randint(25, 60)))
        s = prefix + body
    elif kind < 0.5:
        s = r.choice(["", "a", "m", "z", "hello", "world", "café"])
    else:
        s = r.choice("abcdefmnxyz") + str(r.randint(0, 999))
    return "'" + s.replace("'", "''") + "'"


def rand_bin(r):
    if r.random() < 0.15:
        return "NULL"
    n = r.choice([0, 4, 16, 24, 72])
    hx = "".join(r.choice("0123456789abcdef") for _ in range(n * 2))
    return f"from_hex('{hx}')"


def gen_rows_sql(r, start_id, count, grp_val, all_null_opt=False):
    rows = []
    for k in range(count):
        rid = start_id + k
        b = "NULL" if (all_null_opt or r.random() < 0.15) else r.choice(["true", "false"])
        i = "NULL" if (all_null_opt or r.random() < 0.2) else str(r.randint(-50000, 50000))
        u32 = "NULL" if (all_null_opt or r.random() < 0.15) else str(r.randint(0, 100000))
        u64 = "NULL" if (all_null_opt or r.random() < 0.15) else str(r.randint(0, 1000000))
        if all_null_opt or r.random() < 0.15:
            f = "NULL"
        else:
            f = r.choice(["0.0::FLOAT", "-0.0::FLOAT", "1.5::FLOAT", "-2.25::FLOAT", "'NaN'::FLOAT", f"{r.randint(-500, 500) / 4.0}::FLOAT"])
        if all_null_opt or r.random() < 0.15:
            d = "NULL"
        else:
            d = r.choice(["0.0::DOUBLE", "-0.0::DOUBLE", "10.5::DOUBLE", "'NaN'::DOUBLE", f"{grp_val * 100 + r.randint(1, 50) / 2.0}::DOUBLE"])
        dec9 = "NULL" if (all_null_opt or r.random() < 0.15) else f"{r.randint(-99999, 99999) / 100:.2f}::DECIMAL(9, 2)"
        dec18 = "NULL" if (all_null_opt or r.random() < 0.15) else f"{r.randint(-999999, 999999) / 10000:.4f}::DECIMAL(18, 4)"
        dec30 = "NULL" if (all_null_opt or r.random() < 0.15) else f"{r.randint(-999999, 999999) / 1000000:.6f}::DECIMAL(30, 6)"
        dt = "NULL" if (all_null_opt or r.random() < 0.15) else f"DATE '2024-01-01' + {r.randint(0, 365)}"
        tm = "NULL" if (all_null_opt or r.random() < 0.15) else f"TIME '{r.randint(0,23):02d}:{r.randint(0,59):02d}:{r.randint(0,59):02d}'"
        ts = "NULL" if (all_null_opt or r.random() < 0.15) else f"TIMESTAMP '2024-06-15 {r.randint(0,23):02d}:{r.randint(0,59):02d}:00'"
        tstz = "NULL" if (all_null_opt or r.random() < 0.15) else f"TIMESTAMPTZ '2024-06-15 {r.randint(0,23):02d}:{r.randint(0,59):02d}:00+00'"
        s = "NULL" if all_null_opt else rand_str(r)
        bn = "NULL" if all_null_opt else rand_bin(r)
        uid = "NULL" if (all_null_opt or r.random() < 0.15) else f"CAST('{rid:08x}-1234-4567-89ab-{rid:012x}' AS UUID)"
        arr = "NULL" if (all_null_opt or r.random() < 0.2) else r.choice(["[]", "[1, 2]", "[NULL, 7]", f"[{rid}, {grp_val}]"])
        st = "NULL" if (all_null_opt or r.random() < 0.2) else f"{{'a': {rid}, 'b': 'v{grp_val}'}}"
        upd = str(r.randint(0, 1000))
        rows.append(f"({rid}, {grp_val}, {b}, {i}, {u32}, {u64}, {f}, {d}, {dec9}, {dec18}, {dec30}, {dt}, {tm}, {ts}, {tstz}, {s}, {bn}, {uid}, {arr}, {st}, {upd})")
    return ", ".join(rows)


def run_both(folder_new, folder_main, con_duck, sql, check_reuse=False, mirror_duck=True):
    r_new = run_ice(ICE_BIN, folder_new, f"EXPLAIN ANALYZE {sql}" if check_reuse else sql)
    assert r_new[0] == "OK", (sql, r_new)
    reused = parse_reused(r_new[2]) if check_reuse else 0
    if folder_main is not None:
        r_main = run_ice(MAIN_BIN, folder_main, sql)
        assert r_main[0] == "OK", ("main failed", sql, r_main)
    if mirror_duck:
        con_duck.execute(sql)
    return reused


total_update_reused = 0
total_recast_reused = 0
total_files_checked = 0
total_manifest_compared = 0

CODECS = ["", "zstd", "none", "snappy", "gzip", "lz4"]

for rnd in range(ROUNDS):
    folder_new = os.path.join(W, f"r{rnd}_new")
    folder_main = os.path.join(W, f"r{rnd}_main") if MAIN_BIN else None
    os.makedirs(folder_new, exist_ok=True)
    if folder_main:
        os.makedirs(folder_main, exist_ok=True)
    D = duckdb.connect()
    D.execute("SET TimeZone = 'UTC'")

    t = f"t{rnd}"
    ver = 2 if rnd % 2 == 0 else 3
    codec = CODECS[rnd % len(CODECS)]
    part_kind = rnd % 3  # 0: unpartitioned, 1: identity(grp), 2: bucket(4, id)
    part_sql = "" if part_kind == 0 else ("PARTITIONED BY (grp)" if part_kind == 1 else "PARTITIONED BY (bucket(4, id))")
    # Small row groups by the table's own limit, since only groups of an ordinary size are reused.
    props = [f"'format-version' = '{ver}'", "'write.parquet.row-group-size-bytes' = '4096'"]
    if codec:
        props.append(f"'write.parquet.compression-codec' = '{codec}'")
    if rnd % 3 == 1:
        props.append("'iceblood.parquet.delta-encodings' = 'false'")
    if rnd % 2 == 1:
        props.append("'write.parquet.bloom-filter-enabled.column.id' = 'true'")
        props.append("'write.parquet.bloom-filter-fpp.column.id' = '0.05'")
    if rnd == 2:
        props.append("'write.parquet.dict-size-bytes' = '65536'")

    base_cols = [
        ("id", "BIGINT"), ("grp", "INT"), ("b", "BOOLEAN"), ("i", "INT"),
        ("u32", "UINTEGER"), ("u64", "UBIGINT"), ("f", "FLOAT"), ("d", "DOUBLE"),
        ("dec9", "DECIMAL(9, 2)"), ("dec18", "DECIMAL(18, 4)"), ("dec30", "DECIMAL(30, 6)"),
        ("dt", "DATE"), ("tm", "TIME"), ("ts", "TIMESTAMP"), ("tstz", "TIMESTAMPTZ"),
        ("s", "VARCHAR"), ("bin", "VARBINARY"), ("uid", "UUID"),
        ("arr", "INT[]"), ("st", "STRUCT(a INT, b VARCHAR)"), ("upd", "INT"),
    ]
    col_defs = ", ".join(f"{n} {tp}" + (" NOT NULL" if n == "id" else "") for n, tp in base_cols)
    create_sql = f"CREATE TABLE {t} ({col_defs}) {part_sql} WITH ({', '.join(props)})"
    duck_create_sql = f"CREATE TABLE {t} ({col_defs})"

    r_new = run_ice(ICE_BIN, folder_new, create_sql)
    assert r_new[0] == "OK", (create_sql, r_new)
    if folder_main:
        r_m = run_ice(MAIN_BIN, folder_main, create_sql)
        assert r_m[0] == "OK", r_m
    D.execute(duck_create_sql)

    # Insert 3 separate files (file 0: grp=0, file 1: grp=1 with all-null optionals, file 2: grp=2)
    for fi, (start_id, cnt, grp, all_null) in enumerate([(1, 40, 0, False), (101, 35, 1, True), (201, 45, 2, False)]):
        ins = f"INSERT INTO {t} VALUES {gen_rows_sql(R, start_id, cnt, grp, all_null_opt=all_null)}"
        run_both(folder_new, folder_main, D, ins)

    # Record v3 _row_id before updates/compaction
    row_ids_before = None
    if ver == 3:
        r_rid = run_ice(ICE_BIN, folder_new, f"SELECT id, _row_id FROM {t} ORDER BY id")
        assert r_rid[0] == "OK", r_rid
        row_ids_before = r_rid[1]

    # Optionally delete a few rows from file 0 (grp = 0) so file 0 has deletes while files 1 & 2 stay delete-free
    if rnd % 2 == 1:
        del_sql = f"DELETE FROM {t} WHERE id IN (2, 5, 9)"
        run_both(folder_new, folder_main, D, del_sql)
        if ver == 3:
            row_ids_before = [row for row in row_ids_before if row[0] not in ("2", "5", "9")]

    # 1) Whole-table constant UPDATE (must reuse chunks on all delete-free RGs)
    u1 = run_both(folder_new, folder_main, D, f"UPDATE {t} SET upd = 42", check_reuse=True)
    assert u1 > 0, f"round {rnd}: whole-table constant UPDATE reused 0 chunks"
    total_update_reused += u1
    norm_rows(D, folder_new, t, base_cols)
    total_files_checked += check_pyarrow_files(folder_new, t)
    if folder_main:
        compare_manifests(folder_new, folder_main, t, f"round {rnd} whole-const-update")
        total_manifest_compared += 1

    # 2) Whole-table non-constant UPDATE (expression reads column)
    u2 = run_both(folder_new, folder_main, D, f"UPDATE {t} SET upd = upd + id % 7", check_reuse=True)
    assert u2 > 0, f"round {rnd}: whole-table expr UPDATE reused 0 chunks"
    total_update_reused += u2
    norm_rows(D, folder_new, t, base_cols)
    total_files_checked += check_pyarrow_files(folder_new, t)
    if folder_main:
        compare_manifests(folder_new, folder_main, t, f"round {rnd} whole-expr-update")
        total_manifest_compared += 1

    # 3) Partly proven UPDATE (WHERE proves grp=2 file's RG, leaves grp=0/1 untouched or fallback)
    u3 = run_both(folder_new, folder_main, D, f"UPDATE {t} SET upd = upd + 100 WHERE grp >= 2", check_reuse=True)
    assert u3 > 0, f"round {rnd}: partly proven UPDATE reused 0 chunks"
    total_update_reused += u3
    norm_rows(D, folder_new, t, base_cols)
    total_files_checked += check_pyarrow_files(folder_new, t)
    if folder_main:
        compare_manifests(folder_new, folder_main, t, f"round {rnd} partial-proven-update")
        total_manifest_compared += 1

    # 4) Verify v3 _row_id stayed identical across updates
    if ver == 3:
        r_rid = run_ice(ICE_BIN, folder_new, f"SELECT id, _row_id FROM {t} ORDER BY id")
        assert r_rid[0] == "OK" and r_rid[1] == row_ids_before, (rnd, "v3 _row_id changed across UPDATE")

    # 5) Schema evolution on rounds 0 and 1: promote int->bigint, add column, rename column, drop column
    cur_cols = list(base_cols)
    if rnd in (0, 1):
        for ddl in [
            f"ALTER TABLE {t} ALTER COLUMN i TYPE BIGINT",
            f"ALTER TABLE {t} ADD COLUMN extra VARCHAR",
            f"ALTER TABLE {t} RENAME COLUMN s TO s_new",
            f"ALTER TABLE {t} DROP COLUMN u32",
        ]:
            run_both(folder_new, folder_main, D, ddl)
        cur_cols = [(("s_new" if n == "s" else n), ("BIGINT" if n == "i" else tp)) for n, tp in cur_cols if n != "u32"]
        cur_cols.append(("extra", "VARCHAR"))
        u_ev = run_both(folder_new, folder_main, D, f"UPDATE {t} SET upd = upd + 1", check_reuse=True)
        assert u_ev > 0, f"round {rnd}: post-evolution UPDATE reused 0 chunks"
        total_update_reused += u_ev
        norm_rows(D, folder_new, t, cur_cols)
        total_files_checked += check_pyarrow_files(folder_new, t)
        if folder_main:
            compare_manifests(folder_new, folder_main, t, f"round {rnd} post-evolution-update")
            total_manifest_compared += 1

    # 6) Compaction (rewrite_data_files binpack with rewrite-all)
    # Use a single-file partition or rewrite-all so small files are eligible when single-file (or check compaction reuse on a 1-file table below).
    rc_sql = f"CALL system.rewrite_data_files(table => '{t}', options => map('rewrite-all', 'true'))"
    rc = run_both(folder_new, folder_main, D, rc_sql, check_reuse=True, mirror_duck=False)
    total_recast_reused += rc
    # When partitioned by grp (part_kind == 1), each partition has 1 file, so single-file rewrite-all MUST reuse chunks!
    if part_kind == 1:
        assert rc > 0, f"round {rnd}: single-file partition rewrite_data_files reused 0 chunks"
    norm_rows(D, folder_new, t, cur_cols)
    total_files_checked += check_pyarrow_files(folder_new, t)
    if folder_main:
        compare_manifests(folder_new, folder_main, t, f"round {rnd} rewrite_data_files")
        total_manifest_compared += 1
    if ver == 3:
        r_rid = run_ice(ICE_BIN, folder_new, f"SELECT id, _row_id FROM {t} ORDER BY id")
        assert r_rid[0] == "OK" and r_rid[1] == row_ids_before, (rnd, "v3 _row_id changed across rewrite_data_files")

    D.close()

# 7) Dedicated compaction reuse test on multi-file table with full-sized row groups (row-group-size-bytes)
folder_comp = os.path.join(W, "comp_multi")
folder_comp_main = os.path.join(W, "comp_multi_main") if MAIN_BIN else None
os.makedirs(folder_comp, exist_ok=True)
if folder_comp_main:
    os.makedirs(folder_comp_main, exist_ok=True)
Dc = duckdb.connect()
c_sql = (
    "CREATE TABLE mc (id BIGINT, a VARCHAR, b DOUBLE, c BIGINT, upd INT) "
    "WITH ('write.parquet.row-group-size-bytes' = '65536', 'write.parquet.compression-codec' = 'zstd')"
)
assert run_ice(ICE_BIN, folder_comp, c_sql)[0] == "OK"
if folder_comp_main:
    assert run_ice(MAIN_BIN, folder_comp_main, c_sql)[0] == "OK"
Dc.execute("CREATE TABLE mc (id BIGINT, a VARCHAR, b DOUBLE, c BIGINT, upd INT)")
for batch in range(3):
    ins = (
        f"INSERT INTO mc SELECT i + {batch * 30000} AS id, 'payload_' || cast(i as varchar) || '_padding_text_xyz' AS a, "
        f"cast(i as double) / 3.0 AS b, i * 17 AS c, 1 AS upd FROM range(30000) t(i)"
    )
    run_both(folder_comp, folder_comp_main, Dc, ins)
rc_multi = run_both(
    folder_comp, folder_comp_main, Dc,
    "CALL system.rewrite_data_files(table => 'mc', options => map('rewrite-all', 'true'))",
    check_reuse=True, mirror_duck=False,
)
assert rc_multi > 0, f"multi-file compaction reused 0 chunks"
total_recast_reused += rc_multi
norm_rows(Dc, folder_comp, "mc", [("id", "BIGINT"), ("a", "VARCHAR"), ("b", "DOUBLE"), ("c", "BIGINT"), ("upd", "INT")])
total_files_checked += check_pyarrow_files(folder_comp, "mc")
if folder_comp_main:
    compare_manifests(folder_comp, folder_comp_main, "mc", "multi-file compaction")
    total_manifest_compared += 1
Dc.close()

# 8) CHECK constraints & GENERATED columns
folder_chk = os.path.join(W, "checks")
os.makedirs(folder_chk, exist_ok=True)
assert run_ice(ICE_BIN, folder_chk, "CREATE TABLE ck (id BIGINT, s VARCHAR, upd INT CHECK (upd >= 0), g INT GENERATED ALWAYS AS (upd * 2) VIRTUAL)")[0] == "OK"
assert run_ice(ICE_BIN, folder_chk, "INSERT INTO ck (id, s, upd) VALUES (1, 'a', 10), (2, 'b', 20), (3, 'c', 30)")[0] == "OK"
r_ok = run_ice(ICE_BIN, folder_chk, "EXPLAIN ANALYZE UPDATE ck SET upd = upd + 5")
assert r_ok[0] == "OK", r_ok
u_chk = parse_reused(r_ok[2])
assert u_chk > 0, f"CHECK+GENERATED table UPDATE reused 0 chunks: {r_ok[2]}"
total_update_reused += u_chk
r_bad = run_ice(ICE_BIN, folder_chk, "UPDATE ck SET upd = -1")
assert r_bad[0] == "ERR", "CHECK violation should have failed"
r_sel = run_ice(ICE_BIN, folder_chk, "SELECT id, s, upd, g FROM ck ORDER BY id")
assert r_sel[0] == "OK" and r_sel[1] == [["1", "a", "15", "30"], ["2", "b", "25", "50"], ["3", "c", "35", "70"]], r_sel

# 9) Damaged/corrupt chunk rejection test
folder_dmg = os.path.join(W, "damaged")
os.makedirs(folder_dmg, exist_ok=True)
assert run_ice(ICE_BIN, folder_dmg, "CREATE TABLE dmg (id BIGINT, payload VARCHAR, upd INT)")[0] == "OK"
assert run_ice(ICE_BIN, folder_dmg, "INSERT INTO dmg SELECT i, 'row_' || cast(i as varchar), 0 FROM range(500) t(i)")[0] == "OK"
st_dmg = StaticTable.from_metadata(current_metadata(folder_dmg, "dmg"))
data_files = [
    e.data_file.file_path[7:] if e.data_file.file_path.startswith("file://") else e.data_file.file_path
    for m in st_dmg.current_snapshot().manifests(st_dmg.io)
    for e in m.fetch_manifest_entry(st_dmg.io)
    if e.data_file.content.name == "DATA"
]
assert len(data_files) == 1
p_dmg = data_files[0]
pf_dmg = pq.ParquetFile(p_dmg)
# Corrupt the page header of unchanged column 1 (`payload`) while keeping the Parquet footer valid
cm1 = pf_dmg.metadata.row_group(0).column(1)
off1 = cm1.dictionary_page_offset if cm1.dictionary_page_offset is not None else cm1.data_page_offset
with open(p_dmg, "r+b") as f:
    f.seek(off1)
    f.write(b"\xff" * min(32, cm1.total_compressed_size))
r_dmg = run_ice(ICE_BIN, folder_dmg, "UPDATE dmg SET upd = 1")
assert r_dmg[0] == "ERR", f"expected corrupt source chunk to fail UPDATE, got: {r_dmg}"

# 10) A table of many small files: their rows are merged into ordinary row groups, not kept as one tiny group for each file
folder_many = os.path.join(W, "many")
os.makedirs(folder_many, exist_ok=True)
assert run_ice(ICE_BIN, folder_many, "CREATE TABLE m (a BIGINT, b VARCHAR, c INT)")[0] == "OK"
assert run_ice(ICE_BIN, folder_many, ";".join(f"INSERT INTO m SELECT i, 'v' || i, 0 FROM range({k * 50}, {k * 50 + 50}) t(i)" for k in range(120)))[0] == "OK"
assert run_ice(ICE_BIN, folder_many, "UPDATE m SET c = 1")[0] == "OK"
st_many = StaticTable.from_metadata(current_metadata(folder_many, "m"))
left = [t.file.file_path.removeprefix("file://") for t in st_many.scan().plan_files()]
n_groups = sum(pq.ParquetFile(p).metadata.num_row_groups for p in left)
assert n_groups <= 40, f"120 small files became {n_groups} row groups"
assert run_ice(ICE_BIN, folder_many, "SELECT count(*), sum(a), sum(c) FROM m")[1] == [["6000", str(sum(range(6000))), "6000"]]

# 11) What differs for each row differs between row groups too, and what doesn't still reuses chunks
folder_vol = os.path.join(W, "volatile")
os.makedirs(folder_vol, exist_ok=True)
assert run_ice(ICE_BIN, folder_vol, "CREATE TABLE v (a BIGINT, b VARCHAR, r DOUBLE, u UUID DEFAULT gen_random_uuid(), k BIGINT); CREATE SEQUENCE s")[0] == "OK"
for k in range(2):
    assert run_ice(ICE_BIN, folder_vol, f"INSERT INTO v (a, b) SELECT i, 'v' || i FROM range({k * 200000}, {k * 200000 + 200000}) t(i)")[0] == "OK"
for column, value in [("r", "random()"), ("u", "gen_random_uuid()"), ("u", "uuidv7()"), ("u", "DEFAULT"), ("k", "nextval('s')")]:
    for where in ("", " WHERE a >= 200000"):
        r_vol = run_ice(ICE_BIN, folder_vol, f"UPDATE v SET {column} = {value}{where}")
        assert r_vol[0] == "OK", r_vol
        r_vol = run_ice(ICE_BIN, folder_vol, f"SELECT count(DISTINCT {column}) FROM v")
        assert r_vol[1] == [["400000"]], f"SET {column} = {value}{where}: {r_vol[1]} different values in 400000 rows"
for column, value in [("r", "epoch(now())"), ("k", "a + 1")]:
    r_vol = run_ice(ICE_BIN, folder_vol, f"EXPLAIN ANALYZE UPDATE v SET {column} = {value}")
    assert r_vol[0] == "OK" and parse_reused(r_vol[2]) > 0, f"SET {column} = {value} reused 0 chunks"

print(
    f"seed {SEED} rounds {ROUNDS} reused_update {total_update_reused} "
    f"reused_recast {total_recast_reused} files_checked {total_files_checked} "
    f"manifest_compared {total_manifest_compared} bad 0"
)
good = True
