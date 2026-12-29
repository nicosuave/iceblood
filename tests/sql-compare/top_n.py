# Random top-N queries over 1 to 100 local Parquet files with and without row-group statistics,
# 1 to 3 sort keys (ASC/DESC, NULLS FIRST/LAST), many ties, LIMIT 1..5000 with OFFSET, filters,
# and cache on/off, compared against DuckDB (and an optional second iceblood binary via --main).
# Usage: top_n.py BIN SEED N [--main MAIN_BIN]
import argparse, csv, io, os, random, subprocess, sys, tempfile
import duckdb, pyarrow as pa, pyarrow.parquet as pq

ap = argparse.ArgumentParser()
ap.add_argument("bin")
ap.add_argument("seed", type=int)
ap.add_argument("n", type=int)
ap.add_argument("--main", default=None)
args = ap.parse_args()

R = random.Random(args.seed)
C = R.choice

KEYS = [
    ("k1", "BIGINT"),
    ("k2", "INTEGER"),
    ("ts", "TIMESTAMP"),
    ("s1", "VARCHAR"),
    ("s2", "VARCHAR"),
    ("d1", "DOUBLE"),
]

def make_files(d, nfiles, mode):
    """Creates `nfiles` Parquet files with mixed statistics, codecs, page indexes, ties, and NULLs."""
    con = duckdb.connect()
    con.execute("set threads=2; set timezone='UTC'")
    # Choose row count per file so 1..100 files stay fast while still having enough rows for LIMIT 5000.
    rows_per = max(120, min(12000, 36000 // max(nfiles, 1)))
    if nfiles == 1:
        rows_per = C([6000, 12000])
    for f in range(nfiles):
        base = f * rows_per
        # Mix sorted, overlapping, clustered, and scattered distributions across files.
        if mode == "sorted":
            k1_e = f"(({base} + i) // {C([1, 4, 20])})::BIGINT"
            ts_e = f"timestamp '2020-01-01' + to_seconds(({base} + i) // {C([1, 5, 30])})"
        elif mode == "overlap":
            k1_e = f"((hash(i, {f % 7}) % {C([8, 40, 200])}) + {(f % 5) * 3})::BIGINT"
            ts_e = f"timestamp '2020-01-01' + to_seconds((hash(i, {f % 11}) % {C([10, 60, 500])})::BIGINT)"
        else:
            k1_e = f"(hash(i, {f + 1}) % {C([5, 30, 500])})::BIGINT - 10"
            ts_e = f"timestamp '2020-01-01' + to_seconds((hash(i, {f + 3}) % {C([15, 200, 2000])})::BIGINT)"
        k2_e = f"(hash(i, {f + 13}) % {C([3, 15, 100])})::INTEGER - 5"
        s1_e = f"case when hash(i, {f + 17}) % {C([4, 9])} = 0 then '' else 'pfx_' || (hash(i, {f + 19}) % {C([4, 25, 120])}) end"
        s2_e = f"'tag_' || (hash(i, {f + 23}) % {C([3, 12, 80])})"
        d1_e = f"case when hash(i, {f + 29}) % 31 = 0 then 'nan'::DOUBLE else ((hash(i, {f + 31}) % {C([5, 40])})::DOUBLE - 10.0) / 4.0 end"
        fi_e = f"(hash(i, {f + 37}) % {C([6, 20, 80])})::BIGINT"
        fs_e = f"case when hash(i, {f + 41}) % {C([2, 5, 10])} = 0 then '' else 'w_' || (hash(i, {f + 43}) % {C([5, 30])}) end"
        pay_e = f"'p_' || ({base} + i)"
        # Inject NULLs on some columns/files so NULLS FIRST and NULLS LAST are heavily exercised.
        def maybe_null(expr, salt):
            p = C([0, 0, 3, 7])
            return expr if p == 0 else f"case when hash(i, {salt}) % {p} = 0 then null else {expr} end"
        sql = f"""
            select
                {maybe_null(k1_e, f + 51)} as k1,
                {maybe_null(k2_e, f + 53)} as k2,
                {maybe_null(ts_e, f + 59)} as ts,
                {maybe_null(s1_e, f + 61)} as s1,
                {maybe_null(s2_e, f + 67)} as s2,
                {maybe_null(d1_e, f + 71)} as d1,
                {maybe_null(fi_e, f + 73)} as f_int,
                {maybe_null(fs_e, f + 79)} as f_str,
                {pay_e} as pay
            from range({rows_per}) r(i)
        """
        tbl = con.sql(sql).arrow().read_all()
        # Mix files WITH and WITHOUT row-group statistics, with and without page indexes, and varied RG sizes.
        with_stats = C([True, True, False])
        rg_size = max(64, rows_per // C([1, 2, 4]))
        pq.write_table(
            tbl,
            os.path.join(d, f"f_{f:03d}.parquet"),
            compression=C(["zstd", "snappy"]),
            row_group_size=rg_size,
            write_statistics=with_stats,
            write_page_index=with_stats and C([True, False]),
            data_page_version="1.0",
        )
    con.close()

def gen_query(glob_path):
    nkeys = C([1, 1, 2, 2, 3])
    cols = [k for k, _ in R.sample(KEYS, nkeys)]
    # Select sort keys PLUS payload in subquery or directly so payload reading is exercised,
    # then project to sort keys alone when comparing (ties may return any tied payload row).
    include_pay = C([True, False])
    order_parts = []
    for k in cols:
        order_parts.append(f"{k}{C(['', ' desc'])}{C([' nulls first', ' nulls last'])}")
    order_sql = ", ".join(order_parts)
    lim = C([1, 2, 5, 10, 25, 100, 500, 1000, 2500, 5000])
    off = C([0, 0, 0, 1, 5, 25, 200, 1000])
    off_sql = f" offset {off}" if off else ""
    filt = C([
        "true",
        "f_str <> ''",
        "f_int = 3",
        "f_int in (1, 3, 5)",
        "f_int between 2 and 12 and f_int <> 5",
        "f_int is null",
        "f_int = 3 or f_int is null",
        "f_str = 'w_2'",
        "f_str <> '' and f_int >= 1",
    ])
    sel = ", ".join(cols + (["pay"] if include_pay else []))
    q = f"select {sel} from read_parquet('{glob_path}') where {filt} order by {order_sql} limit {lim}{off_sql}"
    return q, nkeys

def norm_cell(v):
    if v is None or v == "" or v == "NULL":
        return ""
    s = str(v)
    if s.lower() == "nan":
        return "nan"
    if s.endswith(".0") and s[:-2].lstrip("-").isdigit():
        return s[:-2]
    try:
        if "." in s or "e" in s or "E" in s:
            fv = float(s)
            return f"{fv:.9g}"
    except ValueError:
        pass
    return s

def run_iceblood_batch(bin_path, queries, workers, cache_on):
    """Runs all `queries` in one persistent iceblood session, returning list of key-only rows per query."""
    sep_prefix = "__TOPN_Q_"
    lines = []
    for idx, (q, _) in enumerate(queries):
        lines.append(f"SELECT '{sep_prefix}{idx}__';")
        lines.append(q + ";")
    with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False) as tf:
        tf.write("\n".join(lines) + "\n")
        sql_path = tf.name
    try:
        cmd = [bin_path, "--no-init", "--without", "join-cache", "--workers", str(workers), "--mode", "csv", "--file", sql_path]
        if not cache_on:
            cmd[2:2] = ["--cache-memory", "0"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"{bin_path} failed (rc={r.returncode}): {r.stderr[-600:]}")
    finally:
        os.unlink(sql_path)

    # Parse CSV output separated by sentinel queries.
    results = []
    cur = None
    skip_header = False
    reader = csv.reader(io.StringIO(r.stdout))
    q_idx = -1
    for row in reader:
        if len(row) == 1 and row[0].startswith(sep_prefix) and row[0].endswith("__"):
            if cur is not None:
                results.append(cur)
            q_idx += 1
            cur = []
            skip_header = True
            continue
        if q_idx < 0:
            continue
        # Skip the column header row immediately following the sentinel value row (and sentinel's own header).
        if len(row) == 1 and row[0].startswith("'") and sep_prefix in row[0]:
            continue
        if skip_header:
            skip_header = False
            continue
        nkeys = queries[q_idx][1]
        if len(row) == 0 and nkeys == 1:
            row = [""]
        cur.append([norm_cell(v) for v in row[:nkeys]])
    if cur is not None:
        results.append(cur)
    if len(results) != len(queries):
        raise RuntimeError(f"parsed {len(results)} results for {len(queries)} queries")
    return results

def run_duckdb_batch(glob_path, queries):
    con = duckdb.connect()
    con.execute("set threads=2; set timezone='UTC'")
    # Materialize in memory so DuckDB's Parquet reader cannot mis-prune NaN values lacking nan_count.
    con.execute(f"create temp table ref as select * from read_parquet('{glob_path}')")
    src = f"read_parquet('{glob_path}')"
    out = []
    for q, nkeys in queries:
        rows = con.execute(q.replace(src, "ref")).fetchall()
        out.append([[norm_cell(v) for v in r[:nkeys]] for r in rows])
    con.close()
    return out

ok = 0
bad = 0
nonempty = 0
# Distribute N queries across varied file counts (1..100), distributions, cache on/off, and worker counts.
file_counts = [1, 4, 16, 40, 100]
batch_size = min(100, max(20, args.n // 20))
done = 0
round_id = 0

while done < args.n:
    take = min(batch_size, args.n - done)
    nfiles = file_counts[round_id % len(file_counts)]
    mode = C(["sorted", "overlap", "scattered"])
    cache_on = (round_id % 2 == 0)
    workers = C([1, 4, 18])
    round_id += 1
    with tempfile.TemporaryDirectory() as d:
        make_files(d, nfiles, mode)
        glob_path = os.path.join(d, "f_*.parquet")
        qs = [gen_query(glob_path) for _ in range(take)]
        want_duck = run_duckdb_batch(glob_path, qs)
        got_bin = run_iceblood_batch(args.bin, qs, workers, cache_on)
        got_main = run_iceblood_batch(args.main, qs, workers, cache_on) if args.main else None
        for i, ((q, nkeys), wd, gb) in enumerate(zip(qs, want_duck, got_bin)):
            if len(wd) > 0:
                nonempty += 1
            gm = got_main[i] if got_main is not None else wd
            if gb != wd or gb != gm:
                bad += 1
                print(
                    f"BAD round={round_id} files={nfiles} mode={mode} cache={'ON' if cache_on else 'OFF'} w={workers}\n"
                    f"  Q: {q}\n"
                    f"  len bin={len(gb)} duck={len(wd)} main={len(gm)}\n"
                    f"  first diff bin vs duck: {[(a, b) for a, b in zip(gb, wd) if a != b][:2]}\n"
                    f"  first diff bin vs main: {[(a, b) for a, b in zip(gb, gm) if a != b][:2]}",
                    flush=True,
                )
                if bad >= 10:
                    sys.exit(1)
            else:
                ok += 1
    done += take

print(f"seed={args.seed} ok={ok} bad={bad} nonempty={nonempty} rounds={round_id}")
sys.exit(bool(bad))
