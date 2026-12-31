# direct_counts.py BIN SEED N [--check-direct]: random dense/nearly-dense integer and date groupings
# with count-only aggregates, byte wraps (single key with millions of rows), NULL keys, NULL arguments
# (including late NULLs and all-NULL groups), late out-of-range key jumps, negative and type-end keys,
# HAVING, ORDER BY count LIMIT, joins on the result, 1/4/16 workers, and tight memory, against DuckDB.
import argparse, csv, io, os, random, re, shutil, subprocess, sys, tempfile
import duckdb

ap = argparse.ArgumentParser()
ap.add_argument("bin")
ap.add_argument("seed", type=int)
ap.add_argument("n", type=int)
ap.add_argument("--check-direct", action="store_true", help="verify via EXPLAIN ANALYZE that direct counts runs")
args = ap.parse_args()

R = random.Random(args.seed)
C = R.choice

INT_TYPES = [
    ("TINYINT", -128, 127),
    ("SMALLINT", -32768, 32767),
    ("INTEGER", -2147483648, 2147483647),
    ("BIGINT", -9223372036854775808, 9223372036854775807),
    ("UTINYINT", 0, 255),
    ("USMALLINT", 0, 65535),
    ("UINTEGER", 0, 4294967295),
    ("UBIGINT", 0, 18446744073709551615),
    ("DATE", -100000, 100000),
]

def run_duck(con, sql):
    cur = con.execute(sql)
    rows = cur.fetchall()
    out = []
    for row in rows:
        out.append(tuple("NULL" if v is None else str(v) for v in row))
    return out

def run_ice(bin_path, sql, workers, memory=None, temp_dir=None, explain_analyze=False):
    cmd = [bin_path, "--workers", str(workers), "--cache-memory", "0", "--without", "join-cache"]
    if memory is not None:
        cmd += ["--memory", str(memory)]
    if temp_dir is not None:
        cmd += ["--temp", temp_dir]
    if explain_analyze:
        cmd.append(f"EXPLAIN ANALYZE {sql}")
    else:
        cmd.append(sql)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"iceblood failed (rc={r.returncode}):\nSQL: {sql}\nSTDERR: {r.stderr}\nSTDOUT: {r.stdout[:500]}")
    if explain_analyze:
        return r.stdout + r.stderr
    lines = [ln for ln in r.stdout.splitlines() if not ln.startswith("time_us=")]
    if not lines:
        return []
    reader = csv.reader(io.StringIO("\n".join(lines)))
    header = next(reader, None)
    return [tuple(row) for row in reader]

def compare_results(duck_rows, ice_rows, ordered=False, limit_by_count_only=False):
    if limit_by_count_only:
        # Compare only the ordered count column (first sort key) when ties can break arbitrarily.
        d_keys = [r[1] for r in duck_rows]
        i_keys = [r[1] for r in ice_rows]
        return d_keys == i_keys
    if ordered:
        return duck_rows == ice_rows
    return sorted(duck_rows) == sorted(ice_rows)

def key_expr_for_type(tname, lo, hi, base_sql):
    if tname == "DATE":
        return f"(DATE '1970-01-01' + ({base_sql})::INTEGER)"
    if tname == "UBIGINT":
        return f"({base_sql})::UBIGINT"
    return f"({base_sql})::{tname}"

def lit(v, cast_type):
    return f"CAST('{v}' AS {cast_type})"

def make_case_files(con, d, case_idx, tname, tmin, tmax):
    os.makedirs(d, exist_ok=True)
    span_cap = min(tmax - tmin, 4096 if tname not in ("TINYINT", "UTINYINT") else 200)
    span = C([min(span_cap, s) for s in (64, 180, 500, 1500, 3500)])
    if span < 8:
        span = span_cap
    # Choose anchor: near 0, negative, near tmin, or near tmax.
    anchor_kind = C(["zero", "neg", "tmin", "tmax", "mid"])
    if anchor_kind == "tmin":
        lo = tmin
    elif anchor_kind == "tmax":
        lo = tmax - span
    elif anchor_kind == "neg" and tmin < -span - 10:
        lo = -span - R.randint(1, 500)
    elif anchor_kind == "mid" and tmax - tmin > span * 4:
        lo = R.randint(max(tmin, -50000), min(tmax - span, 50000))
    else:
        lo = max(tmin, 0)
    lo = max(tmin, min(lo, tmax - span))

    nfiles = C([1, 2, 4, 6])
    rows_per = C([600, 1500, 4000])
    # Include late out-of-range jump on some cases.
    late_jump = R.random() < 0.45 and (tmax - tmin) > span * 4
    null_keys = R.random() < 0.55
    # Late NULLs in x (non-null in early files, NULLs in later files) to exercise lazy array split!
    late_x_nulls = R.random() < 0.5
    all_null_key = lo + R.randint(0, max(1, span - 1))
    exact_256_key = lo + R.randint(0, max(1, span - 1))
    dense_step = C([1, 1, 1, 2, 3])  # dense vs nearly dense (holes)

    for f in range(nfiles):
        salt = case_idx * 1009 + f * 37 + args.seed
        # Base dense offset in [0, span]
        off = f"((hash(i, {salt}) % {max(1, span // dense_step)}) * {dense_step})"
        if tname == "UBIGINT" and lo > 9223372036854775807:
            k_raw = f"({lit(lo, 'UBIGINT')} + {off}::UBIGINT)"
        else:
            k_raw = f"({lit(lo, 'BIGINT')} + {off}::BIGINT)"

        # Late out-of-range jump in the last file
        if late_jump and f == nfiles - 1:
            if tname == "DATE":
                jump_val = f"({lo + span + 50000 if lo + span + 50000 < tmax else tmin + 10} + (hash(i, {salt + 1}) % 50))"
            elif tname == "UBIGINT":
                jump_val = f"({lit(tmin + 5 if lo > 100000 else tmax - 100, 'UBIGINT')} + (hash(i, {salt + 1}) % 50)::UBIGINT)"
            else:
                if tmax - (lo + span) > 10000:
                    jump_val = f"({lit(lo + span + 5000, 'BIGINT')} + (hash(i, {salt + 1}) % 50)::BIGINT)"
                else:
                    jump_val = f"({lit(tmin, 'BIGINT')} + (hash(i, {salt + 1}) % 50)::BIGINT)"
            k_raw = f"CASE WHEN i % 3 = 0 THEN {jump_val} ELSE {k_raw} END"

        k_sql = key_expr_for_type(tname, tmin, tmax, k_raw)
        if null_keys:
            k_sql = f"CASE WHEN hash(i, {salt + 2}) % 17 = 0 THEN NULL ELSE {k_sql} END"

        # Inject exact 256-row wrap key and all-NULL-argument key in file 0
        extra_union = ""
        if f == 0:
            ct = "UBIGINT" if tname == "UBIGINT" else "BIGINT"
            k256 = key_expr_for_type(tname, tmin, tmax, lit(exact_256_key, ct))
            knull = key_expr_for_type(tname, tmin, tmax, lit(all_null_key, ct))
            extra_union = f"""
                UNION ALL SELECT {k256} AS k, (i % 5)::INTEGER AS x, (CASE WHEN i % 3 = 0 THEN NULL ELSE 'v' || (i % 7) END) AS y FROM range(256) t2(i)
                UNION ALL SELECT {knull} AS k, NULL::INTEGER AS x, NULL::VARCHAR AS y FROM range(256) t3(i)
            """

        if late_x_nulls and f < max(1, nfiles // 2):
            x_sql = f"(hash(i, {salt + 3}) % 100)::INTEGER"
        else:
            x_sql = f"CASE WHEN hash(i, {salt + 3}) % 4 = 0 THEN NULL ELSE (hash(i, {salt + 4}) % 100)::INTEGER END"
        y_sql = f"CASE WHEN hash(i, {salt + 5}) % 5 = 0 THEN NULL ELSE 's_' || (hash(i, {salt + 6}) % 20) END"

        con.execute(f"""
            COPY (
                SELECT {k_sql} AS k, {x_sql} AS x, {y_sql} AS y FROM range({rows_per}) r(i)
                {extra_union}
            ) TO '{d}/f{f:02d}.parquet' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 512)
        """)

    # Also write a small dimension table for join-on-result tests.
    dim_path = f"{d}/dim.parquet"
    ct = "UBIGINT" if tname == "UBIGINT" else "BIGINT"
    dim_k = key_expr_for_type(tname, tmin, tmax, f"({lit(lo, ct)} + i::{ct})")
    con.execute(f"COPY (SELECT {dim_k} AS dk, (i % 7)::INTEGER AS grp FROM range({min(span + 1, 200)}) r(i)) TO '{dim_path}' (FORMAT PARQUET)")
    return f"read_parquet('{d}/f*.parquet')", f"read_parquet('{dim_path}')"

def run_million_wrap_case(con, root, direct_hits):
    """Dedicated stress test: 1 key with 2,000,000 rows (7,812 wraps!) + dense 70k keys, 1/4/16 workers + tight memory."""
    d = os.path.join(root, "million_wrap")
    os.makedirs(d, exist_ok=True)
    # 4 files: 500k rows of hot key 42 + 25k dense background keys in [0, 70000) + some NULLs & out-of-range keys
    for f in range(4):
        con.execute(f"""
            COPY (
                SELECT 42::BIGINT AS k, (CASE WHEN i % 10 = 0 THEN NULL ELSE i END)::BIGINT AS x FROM range(500000) r(i)
                UNION ALL
                SELECT ((hash(i, {100 + f}) % 70000))::BIGINT AS k, (CASE WHEN i % 7 = 0 THEN NULL ELSE i END)::BIGINT AS x FROM range(120000) r(i)
                UNION ALL
                SELECT (CASE WHEN i % 3 = 0 THEN NULL WHEN i % 3 = 1 THEN -999999999::BIGINT ELSE 999999999::BIGINT END) AS k, i::BIGINT AS x FROM range(300) r(i)
            ) TO '{d}/f{f}.parquet' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 65536)
        """)
    src = f"read_parquet('{d}/f*.parquet')"
    queries = [
        (f"SELECT k, count(*) AS c, count(x) AS cx FROM {src} GROUP BY k HAVING count(*) >= 200 OR k IS NULL OR k < 0 OR k > 100000 ORDER BY k NULLS LAST", True, False),
        (f"SELECT sum(c), sum(cx), count(*) FROM (SELECT k, count(*) AS c, count(x) AS cx FROM {src} GROUP BY k)", False, False),
        (f"SELECT k, count(*) AS c FROM {src} GROUP BY k ORDER BY c DESC, k ASC LIMIT 25", True, False),
    ]
    temp_dir = os.path.join(root, "spill_tmp")
    os.makedirs(temp_dir, exist_ok=True)
    for qi, (sql, ordered, lim_only) in enumerate(queries):
        duck_rows = run_duck(con, sql)
        for w in (1, 4, 16):
            mem = 200 if (qi == 0 and w == 16) else None
            ice_rows = run_ice(args.bin, sql, w, memory=mem, temp_dir=temp_dir if mem else None)
            if not compare_results(duck_rows, ice_rows, ordered=ordered, limit_by_count_only=lim_only):
                sys.exit(f"MISMATCH in million_wrap q={qi} w={w}:\nduck={duck_rows[:10]}\nice={ice_rows[:10]}")
        if args.check_direct:
            ea = run_ice(args.bin, sql, 4, explain_analyze=True)
            if "direct counts" in ea:
                direct_hits[0] += 1

def main():
    root = tempfile.mkdtemp(prefix="direct_counts_")
    con = duckdb.connect()
    con.execute("SET threads=4")
    direct_hits = [0]
    checked = 0
    try:
        # 1. Dedicated 2M-row single-key byte-wrap + dense 70k-key test (triggers direct counts even on normal release build!)
        run_million_wrap_case(con, root, direct_hits)
        checked += 9
        print(f"million_wrap passed (direct_hits={direct_hits[0]})", flush=True)

        # 2. Random cases across all integer types and dates
        temp_dir = os.path.join(root, "tmp_spill")
        os.makedirs(temp_dir, exist_ok=True)
        for case_idx in range(args.n):
            tname, tmin, tmax = INT_TYPES[case_idx % len(INT_TYPES)] if case_idx < len(INT_TYPES) else C(INT_TYPES)
            d = os.path.join(root, f"c{case_idx}")
            src, dim = make_case_files(con, d, case_idx, tname, tmin, tmax)
            # Pick query shape
            shape = C(["counts", "multi_counts", "distinct", "having", "order_limit", "order_limit_ties", "join_result", "count_key"])
            if shape == "counts":
                sql = f"SELECT k, count(*) AS c, count(x) AS cx FROM {src} GROUP BY k"
                ordered, lim_only = False, False
            elif shape == "multi_counts":
                sql = f"SELECT k, count(*) AS c, count(x) AS cx, count(y) AS cy FROM {src} GROUP BY k"
                ordered, lim_only = False, False
            elif shape == "distinct":
                sql = f"SELECT DISTINCT k FROM {src}"
                ordered, lim_only = False, False
            elif shape == "having":
                thresh = C([1, 3, 10, 200])
                sql = f"SELECT k, count(*) AS c, count(x) AS cx FROM {src} GROUP BY k HAVING count(*) >= {thresh} AND count(x) >= 0"
                ordered, lim_only = False, False
            elif shape == "order_limit":
                lim = C([5, 20, 100])
                sql = f"SELECT k, count(*) AS c, count(x) AS cx FROM {src} GROUP BY k ORDER BY c DESC, k ASC NULLS LAST LIMIT {lim}"
                ordered, lim_only = True, False
            elif shape == "order_limit_ties":
                lim = C([5, 15, 50])
                sql = f"SELECT k, count(*) AS c FROM {src} GROUP BY k ORDER BY c DESC LIMIT {lim}"
                ordered, lim_only = True, True
            elif shape == "join_result":
                jkind = C(["LEFT JOIN", "INNER JOIN"])
                sql = f"""
                    SELECT d.grp, count(*) AS n_keys, coalesce(sum(g.c), 0) AS tot_c, coalesce(sum(g.cx), 0) AS tot_cx
                    FROM {dim} d {jkind} (SELECT k, count(*) AS c, count(x) AS cx FROM {src} GROUP BY k) g
                    ON d.dk = g.k
                    GROUP BY d.grp
                """
                ordered, lim_only = False, False
            else:
                sql = f"SELECT k, count(k) AS ck, count(*) AS c FROM {src} GROUP BY k"
                ordered, lim_only = False, False

            duck_rows = run_duck(con, sql)
            w = C([1, 4, 16])
            mem = 4 if (case_idx % 5 == 0) else None
            ice_rows = run_ice(args.bin, sql, w, memory=mem, temp_dir=temp_dir if mem else None)
            if not compare_results(duck_rows, ice_rows, ordered=ordered, limit_by_count_only=lim_only):
                sys.exit(f"MISMATCH case={case_idx} type={tname} shape={shape} w={w} mem={mem}\nSQL: {sql}\nduck({len(duck_rows)}): {duck_rows[:10]}\nice({len(ice_rows)}): {ice_rows[:10]}")
            checked += 1
            if args.check_direct and case_idx < 25 and mem is None:
                ea = run_ice(args.bin, sql, w, explain_analyze=True)
                if "direct counts" in ea:
                    direct_hits[0] += 1
            shutil.rmtree(d, ignore_errors=True)
        print(f"ok: {checked} queries matched DuckDB (seed={args.seed}, direct_hits={direct_hits[0]})", flush=True)
        if args.check_direct and direct_hits[0] == 0:
            sys.exit("ERROR: direct counts path NEVER triggered!")
    finally:
        con.close()
        shutil.rmtree(root, ignore_errors=True)

if __name__ == "__main__":
    main()
