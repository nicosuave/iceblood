"""not_equal_pruning.py ICEBLOOD: compare <> / IS DISTINCT FROM / <> OR IS NULL pruning against DuckDB.

Covers row-group and cached-footer pre-pruning (`overlap_ppm` with `but`) across:
1. Doubles and floats with NaNs, signed zeros (-0.0/+0.0), infinities, and NULLs (single-value min=max=v + NaN,
   all-NaN, all-NULL, mixed-NULL + v, pure v), both with and without statistics nan_count.
2. Nulls on integers, strings, timestamps, and decimals (`x <> v`, `x <> v OR x IS NULL`, `x IS DISTINCT FROM v`,
   `x NOT IN (v)`, all-null and mixed-null row groups/files).
3. Timestamps with coarser/different units (TIMESTAMP_MILLIS, TIMESTAMP_MICROS, TIMESTAMP_NANOS with sub-microsecond
   values, INT96, and mixed-unit multi-file globs) and Decimals with coarser/different scales and encodings
   (INT32, INT64, FLBA(16) wide 128-bit, mixed-scale multi-file globs via union_by_name).

Runs queries twice on `iceblood serve` (cold + warm cached footers, exercising `prescan_plan` pre-pruning) and
compares every result against DuckDB.
"""
import datetime, decimal, math, os, shutil, socket, subprocess, sys, tempfile, time, urllib.request
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

ICE = os.path.abspath(sys.argv[1])
root = tempfile.mkdtemp(prefix="iceblood-ne-prune-")
db = duckdb.connect()
db.execute("SET threads = 2; SET TimeZone = 'UTC'")


def write_parquet(path, table, **kwargs):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pq.write_table(table, path, **kwargs)


def make_reals():
    d = f"{root}/reals"
    os.makedirs(d)
    # 6 files: each has distinct stats edge cases so prescan_plan sees 1-RG and multi-RG files
    cases = [
        # File 0: min=max=5.0 PLUS NaN rows (bounds exclude NaN; must NOT prune x <> 5.0!)
        ([0, 1, 2, 3], [5.0, 5.0, math.nan, math.nan]),
        # File 1: pure 5.0 (SHOULD prune x <> 5.0)
        ([10, 11, 12, 13], [5.0, 5.0, 5.0, 5.0]),
        # File 2: 5.0 + NULLs (must NOT prune x <> 5.0 OR x IS NULL, or x IS DISTINCT FROM 5.0)
        ([20, 21, 22, 23], [5.0, None, 5.0, None]),
        # File 3: all NULLs
        ([30, 31, 32, 33], [None, None, None, None]),
        # File 4: all NaNs
        ([40, 41, 42, 43], [math.nan, math.nan, math.nan, math.nan]),
        # File 5: -0.0, +0.0, NaN, inf, -inf, NULL
        ([50, 51, 52, 53, 54, 55], [-0.0, 0.0, math.nan, math.inf, -math.inf, None]),
        # File 6: pure -0.0 and +0.0 (both equal 0.0 in SQL)
        ([60, 61, 62, 63], [-0.0, 0.0, -0.0, 0.0]),
        # File 7: pure -0.0 and +0.0 PLUS NaN
        ([70, 71, 72, 73], [-0.0, 0.0, math.nan, -0.0]),
    ]
    for idx, (ids, vals) in enumerate(cases):
        f32 = [None if v is None else v for v in vals]
        tbl = pa.table({
            "i": pa.array(ids, type=pa.int64()),
            "d": pa.array(vals, type=pa.float64()),
            "f": pa.array(f32, type=pa.float32()),
        })
        write_parquet(f"{d}/f{idx}.parquet", tbl, row_group_size=len(ids), write_page_index=True)
    # Also write one multi-RG file via iceblood/DuckDB (which writes nan_count) and one via pyarrow
    db.execute(f"CREATE OR REPLACE TABLE r_all AS SELECT * FROM '{d}/*.parquet' ORDER BY i")
    db.execute(f"COPY r_all TO '{root}/reals_duck.parquet' (FORMAT parquet, ROW_GROUP_SIZE 4)")


def make_nulls():
    d = f"{root}/nulls"
    os.makedirs(d)
    cases = [
        # File 0: pure 7
        ([0, 1, 2], [7, 7, 7], ["a", "a", "a"]),
        # File 1: 7 + NULLs
        ([10, 11, 12], [7, None, 7], ["a", None, "a"]),
        # File 2: all NULLs
        ([20, 21, 22], [None, None, None], [None, None, None]),
        # File 3: 7 and 8
        ([30, 31, 32], [7, 8, 7], ["a", "b", "a"]),
        # File 4: pure 9
        ([40, 41, 42], [9, 9, 9], ["c", "c", "c"]),
    ]
    for idx, (ids, xs, ss) in enumerate(cases):
        tbl = pa.table({
            "i": pa.array(ids, type=pa.int64()),
            "x": pa.array(xs, type=pa.int64()),
            "s": pa.array(ss, type=pa.string()),
        })
        write_parquet(f"{d}/f{idx}.parquet", tbl, row_group_size=len(ids), write_page_index=True)


def make_timestamps():
    # 1. TIMESTAMP(MILLIS) standalone (coarser unit than iceblood's microsecond TIMESTAMP)
    t0 = datetime.datetime(2024, 1, 1, 0, 0, 0)
    t1 = datetime.datetime(2024, 1, 1, 0, 0, 0, 1000)  # +1 ms
    d_ms = f"{root}/ts_ms"
    os.makedirs(d_ms)
    for idx, (ids, vals) in enumerate([
        ([0, 1, 2], [t0, t0, t0]),
        ([10, 11, 12], [t0, None, t0]),
        ([20, 21, 22], [None, None, None]),
        ([30, 31, 32], [t0, t1, t0]),
    ]):
        tbl = pa.table({"i": pa.array(ids, type=pa.int64()), "ts": pa.array(vals, type=pa.timestamp("ms"))})
        write_parquet(f"{d_ms}/f{idx}.parquet", tbl, row_group_size=len(ids), coerce_timestamps="ms", allow_truncated_timestamps=True)

    # 2. TIMESTAMP(NANOS) with sub-microsecond differences (coarser microsecond comparison MUST NOT prune!)
    ns_base = 1704067200_000_000_000  # 2024-01-01 00:00:00.000000000
    d_ns = f"{root}/ts_ns"
    os.makedirs(d_ns)
    for idx, (ids, vals) in enumerate([
        ([0, 1, 2], [ns_base, ns_base, ns_base]),
        ([10, 11, 12], [ns_base + 123, ns_base + 123, ns_base + 123]),
        ([20, 21, 22], [ns_base, ns_base + 456, None]),
        ([30, 31, 32], [None, None, None]),
    ]):
        tbl = pa.table({"i": pa.array(ids, type=pa.int64()), "ts": pa.array(vals, type=pa.timestamp("ns"))})
        write_parquet(f"{d_ns}/f{idx}.parquet", tbl, row_group_size=len(ids))

    # 3. Mixed TIMESTAMP(MILLIS) + TIMESTAMP(MICROS) + TIMESTAMP(NANOS) via union_by_name
    d_mix = f"{root}/ts_mix"
    os.makedirs(d_mix)
    write_parquet(f"{d_mix}/f0_ms.parquet", pa.table({"i": pa.array([0, 1], pa.int64()), "ts": pa.array([t0, t0], pa.timestamp("ms"))}), coerce_timestamps="ms")
    write_parquet(f"{d_mix}/f1_us.parquet", pa.table({"i": pa.array([10, 11], pa.int64()), "ts": pa.array([t0, datetime.datetime(2024, 1, 1, 0, 0, 0, 5)], pa.timestamp("us"))}))
    write_parquet(f"{d_mix}/f2_ns.parquet", pa.table({"i": pa.array([20, 21, 22], pa.int64()), "ts": pa.array([ns_base, ns_base + 123, None], pa.timestamp("ns"))}))

    # 4. INT96 timestamps (deprecated Impala/Spark format with sub-microsecond nanos)
    d_i96 = f"{root}/ts_int96"
    os.makedirs(d_i96)
    write_parquet(f"{d_i96}/f0.parquet", pa.table({"i": pa.array([0, 1, 2], pa.int64()), "ts": pa.array([ns_base, ns_base, ns_base], pa.timestamp("ns"))}), use_deprecated_int96_timestamps=True)
    write_parquet(f"{d_i96}/f1.parquet", pa.table({"i": pa.array([10, 11, 12], pa.int64()), "ts": pa.array([ns_base + 250, ns_base + 250, None], pa.timestamp("ns"))}), use_deprecated_int96_timestamps=True)


def make_decimals():
    D = decimal.Decimal
    # 1. Mixed-scale decimals across files (DECIMAL(9,2) INT32 + DECIMAL(18,4) INT64 + DECIMAL(38,6) FLBA16)
    d_mix = f"{root}/dec_mix"
    os.makedirs(d_mix)
    write_parquet(f"{d_mix}/f0_s2.parquet", pa.table({
        "i": pa.array([0, 1, 2], pa.int64()),
        "v": pa.array([D("1.23"), D("1.23"), D("1.23")], pa.decimal128(9, 2)),
    }))
    write_parquet(f"{d_mix}/f1_s2_null.parquet", pa.table({
        "i": pa.array([10, 11, 12], pa.int64()),
        "v": pa.array([D("1.23"), None, D("1.23")], pa.decimal128(9, 2)),
    }))
    write_parquet(f"{d_mix}/f2_s4.parquet", pa.table({
        "i": pa.array([20, 21, 22], pa.int64()),
        "v": pa.array([D("1.2300"), D("1.2301"), D("1.2300")], pa.decimal128(18, 4)),
    }))
    write_parquet(f"{d_mix}/f3_s6_wide.parquet", pa.table({
        "i": pa.array([30, 31, 32, 33], pa.int64()),
        "v": pa.array([D("1.230000"), D("1.230001"), D("99999999999999999999.123456"), None], pa.decimal128(38, 6)),
    }))
    write_parquet(f"{d_mix}/f4_s6_const.parquet", pa.table({
        "i": pa.array([40, 41], pa.int64()),
        "v": pa.array([D("1.230000"), D("1.230000")], pa.decimal128(38, 6)),
    }))
    # 2. Pure DECIMAL(38, 6) standalone with 128-bit values > i64 and small equal values
    d_wide = f"{root}/dec_wide"
    os.makedirs(d_wide)
    write_parquet(f"{d_wide}/f0.parquet", pa.table({
        "i": pa.array([0, 1, 2], pa.int64()),
        "v": pa.array([D("5.000000"), D("5.000000"), D("5.000000")], pa.decimal128(38, 6)),
    }))
    write_parquet(f"{d_wide}/f1.parquet", pa.table({
        "i": pa.array([10, 11, 12], pa.int64()),
        "v": pa.array([D("5.000000"), D("12345678901234567890123.456789"), None], pa.decimal128(38, 6)),
    }))
    write_parquet(f"{d_wide}/f2.parquet", pa.table({
        "i": pa.array([20, 21], pa.int64()),
        "v": pa.array([D("5.000000"), None], pa.decimal128(38, 6)),
    }))


make_reals()
make_nulls()
make_timestamps()
make_decimals()
# Sleep >2s so files pass SETTLED_NS and footers are cached on serve (exercising prescan_plan on run 2)
time.sleep(2.2)

QUERIES = []
# Reals (both multi-file glob and DuckDB-written multi-RG file)
# Note: pyarrow omits Statistics.nan_count; DuckDB's Parquet reader assumes no NaNs when nan_count is absent
# (see write_nans.py), so compare against DuckDB's in-memory table `r_all` for exact SQL semantics.
for src in (f"'{root}/reals/*.parquet'", f"'{root}/reals_duck.parquet'"):
    for col in ("d", "f"):
        for val in ("5.0::DOUBLE", "0.0::DOUBLE", "(-0.0)::DOUBLE", "'nan'::DOUBLE", "'inf'::DOUBLE"):
            for pred in (
                f"{col} <> {val}",
                f"{col} <> {val} OR {col} IS NULL",
                f"{col} IS DISTINCT FROM {val}",
            ):
                QUERIES.append((
                    f"SELECT count(*), coalesce(sum(i), 0) FROM {src} WHERE {pred}",
                    f"SELECT count(*), coalesce(sum(i), 0) FROM r_all WHERE {pred}",
                ))

# Nulls on int and string
src = f"'{root}/nulls/*.parquet'"
for pred in (
    "x <> 7",
    "x <> 7 OR x IS NULL",
    "x IS DISTINCT FROM 7",
    "x NOT IN (7)",
    "x NOT IN (7) OR x IS NULL",
    "x <> 7 AND x <> 9",
    "NOT (x = 7)",
    "s <> 'a'",
    "s <> 'a' OR s IS NULL",
    "s IS DISTINCT FROM 'a'",
):
    q = f"SELECT count(*), coalesce(sum(i), 0) FROM {src} WHERE {pred}"
    QUERIES.append((q, q))

# Timestamps (MILLIS, NANOS, mixed union_by_name, INT96)
for src in (
    f"'{root}/ts_ms/*.parquet'",
    f"'{root}/ts_ns/*.parquet'",
    f"read_parquet('{root}/ts_mix/*.parquet', union_by_name=true)",
    f"'{root}/ts_int96/*.parquet'",
):
    for lit in (
        "TIMESTAMP '2024-01-01 00:00:00'",
        "TIMESTAMP '2024-01-01 00:00:00.000000'",
        "TIMESTAMP '2024-01-01 00:00:00.001000'",
        "TIMESTAMP_NS '2024-01-01 00:00:00.000000123'",
        "TIMESTAMP_NS '2024-01-01 00:00:00.000000250'",
    ):
        for pred in (
            f"ts <> {lit}",
            f"ts <> {lit} OR ts IS NULL",
            f"ts IS DISTINCT FROM {lit}",
        ):
            q = f"SELECT count(*), coalesce(sum(i), 0) FROM {src} WHERE {pred}"
            QUERIES.append((q, q))

# Decimals (mixed scale via union_by_name, and wide 128-bit DECIMAL(38,6))
for src, lits in (
    (f"read_parquet('{root}/dec_mix/*.parquet', union_by_name=true)", ("1.23", "1.2300", "1.2301", "1.230000", "1.230001")),
    (f"'{root}/dec_wide/*.parquet'", ("5.000000", "5", "12345678901234567890123.456789")),
):
    for lit in lits:
        for pred in (
            f"v <> {lit}",
            f"v <> {lit} OR v IS NULL",
            f"v IS DISTINCT FROM {lit}",
        ):
            q = f"SELECT count(*), coalesce(sum(i), 0) FROM {src} WHERE {pred}"
            QUERIES.append((q, q))

with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]

srv = subprocess.Popen(
    [ICE, "serve", "--listen", f"127.0.0.1:{port}", "--workers", "4", "--allow-paths", "--no-init"],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.PIPE,
)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
bad = 0
checked = 0
try:
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", port)).close()
            break
        except OSError:
            time.sleep(0.05)

    for sql, ref_sql in QUERIES:
        want = db.execute(ref_sql).fetchall()
        # Run twice: pass 1 populates cached footers, pass 2 exercises cached-footer prescan_plan pre-pruning
        for run in (1, 2):
            checked += 1
            body = opener.open(urllib.request.Request(f"http://127.0.0.1:{port}/v1/query", sql.encode()), timeout=60).read()
            got = [tuple(x.values()) for x in pa.ipc.open_stream(body).read_all().to_pylist()]
            if got != want:
                bad += 1
                print(f"BAD (pass {run}): {sql}\n  got:  {got}\n  want: {want}", flush=True)
finally:
    srv.terminate()
    srv.wait()
    shutil.rmtree(root, ignore_errors=True)

print(f"{len(QUERIES)} queries ({checked} runs), {bad} bad")
sys.exit(bad > 0)
