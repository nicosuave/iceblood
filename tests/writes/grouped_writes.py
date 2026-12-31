#!/usr/bin/env python3
"""grouped_writes.py ICEBLOOD [SEED [ROUNDS]]: random comparison test for streamed grouped COPY, CTAS and INSERT.

Covers 1 to 2,000,000 groups, 1 to 4 keys, texts, NULLs, nested values, DISTINCT aggregates, list(), HAVING,
computed columns, Parquet/CSV/PER_THREAD_OUTPUT/PARTITION_BY COPY, Iceberg CTAS/INSERT (few large and many small
files), workers 1/4/16, --memory 200 and unlimited, repeated runs checking timing-independent file counts/names/row
groups, failed/repeated statement cleanup, type-widening restart, and ORDER BY / LIMIT / DISTINCT ON / window above
grouping, verified against DuckDB.
"""
import glob, os, random, shutil, subprocess, sys, tempfile, time
import duckdb

BIN = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 14
R = random.Random(SEED)
C = R.choice

t0 = time.perf_counter()
W = tempfile.mkdtemp(prefix="iceblood-grouped-")
D = duckdb.connect()
bad = 0
checked = 0


def run_ib(sql, workers=4, memory=None, folder=None, expect_fail=False):
    cmd = [BIN, "--no-init", "--workers", str(workers)]
    if memory is not None:
        cmd += ["--memory", str(memory)]
    if folder is not None:
        cmd += ["--folder", folder]
    cmd.append(sql)
    p = subprocess.run(cmd, capture_output=True, text=True)
    if expect_fail:
        if p.returncode == 0:
            sys.exit(f"EXPECTED FAIL but succeeded: {sql}")
        return p.stderr
    if p.returncode != 0:
        sys.exit(f"ICEBLOOD FAILED (rc={p.returncode}): {sql}\n{p.stderr[-1500:]}")
    return p.stdout


def file_shape(pattern):
    files = sorted(glob.glob(pattern, recursive=True))
    rel = [os.path.relpath(f, os.path.commonpath(files)) if len(files) > 1 else os.path.basename(f) for f in files]
    if not files:
        return ([], 0, 0)
    rgs = D.execute(
        f"select count(*) from (select distinct file_name, row_group_id from parquet_metadata([{', '.join(repr(f) for f in files)}]))"
    ).fetchone()[0]
    return (rel, len(files), rgs)


def compare_parquet(label, read_expr, want_sql, cols):
    global checked
    # Compare exact row count and order-independent aggregate signature over all columns.
    sig = ", ".join(f"sum(hash({c})::hugeint)" for c in cols)
    got = D.execute(f"select count(*), {sig} from {read_expr}").fetchone()
    want = D.execute(f"select count(*), {sig} from ({want_sql}) q").fetchone()
    if got != want:
        sys.exit(f"MISMATCH [{label}]:\n  sql: {want_sql}\n  got:  {got}\n  want: {want}")
    checked += 1


def compare_csv(label, path, want_sql, cols):
    global checked
    # Compare via DuckDB CSV reader casting to varchar for exact value equality.
    sig = ", ".join(f"sum(hash({c}::varchar)::hugeint)" for c in cols)
    got = D.execute(f"select count(*), {sig} from read_csv('{path}', header=true, all_varchar=true)").fetchone()
    want = D.execute(f"select count(*), {sig} from ({want_sql}) q").fetchone()
    if got != want:
        sys.exit(f"CSV MISMATCH [{label}]:\n  sql: {want_sql}\n  got:  {got}\n  want: {want}")
    checked += 1


try:
    os.mkdir(f"{W}/src")
    # 1. Multi-type source (180k rows, sorted by id, texts, NULLs, nested struct & list).
    D.execute(f"""
        copy (
            select
                i::bigint as id,
                (i // 3)::bigint as grp_sorted,
                (hash(i) % 50000)::bigint as k1,
                case when i % 11 = 0 then null else (hash(i, 1) % 300)::int end as k2,
                case when i % 13 = 0 then null else 't_' || (hash(i, 2) % 400)::varchar end as kt,
                'p' || (hash(i, 3) % 4)::varchar as part,
                case when i % 17 = 0 then null else (hash(i, 4) % 1000)::bigint end as v,
                case when i % 19 = 0 then null else ((hash(i, 5) % 10000) / 100.0)::decimal(10, 2) end as dec_v,
                case when i % 23 = 0 then null else 's_' || (hash(i, 6) % 200)::varchar end as sv,
                case when i % 7 = 0 then null else {{'a': (i % 9)::int, 'b': 'x' || (i % 5)::varchar}} end as st,
                case when i % 9 = 0 then null else [(i % 7)::int, (i % 3)::int] end as arr
            from range(180000) r(i)
        ) to '{W}/src/base.parquet' (row_group_size 20000)
    """)
    BASE = f"'{W}/src/base.parquet'"

    # 2. Single 2M-group source (4M rows -> 2M sorted groups, ~25 MB on disk).
    D.execute(f"""
        copy (
            select
                (i // 2)::bigint as sk,
                (i % 50)::bigint as v,
                'p' || (i % 3)::varchar as p
            from range(4000000) r(i)
        ) to '{W}/src/big2m.parquet' (row_group_size 250000)
    """)
    BIG2M = f"'{W}/src/big2m.parquet'"

    # ---- Single 2M-group case: repeat twice and verify identical files, RGs, and rows vs DuckDB ----
    q2m = f"select sk, sum(v) as sv from {BIG2M} group by sk"
    shapes = []
    for rep in range(2):
        out = f"{W}/big2m_rep{rep}.parquet"
        run_ib(f"copy ({q2m}) to '{out}'", workers=16)
        shapes.append(file_shape(out))
        if rep == 0:
            compare_parquet("2m_sorted_1file", f"read_parquet('{out}')", q2m, ["sk", "sv"])
        os.remove(out)
    if shapes[0][1:] != shapes[1][1:]:
        sys.exit(f"2M sorted 1-file non-deterministic: {shapes}")

    # Small-data CTAS determinism (<= 200k rows) and PARTITION_BY filename/RG determinism.
    q_det = f"select grp_sorted, sum(v) as sv from {BASE} group by grp_sorted"
    ctas_shapes = []
    for rep in range(2):
        cat = f"{W}/cat_det_{rep}"
        os.mkdir(cat)
        run_ib(f"create table tdet as {q_det}", workers=16, folder=cat)
        ctas_shapes.append(file_shape(f"{cat}/tdet/data/*.parquet"))
        if rep == 0:
            compare_parquet("ctas_det", f"read_parquet('{cat}/tdet/data/*.parquet')", q_det, ["grp_sorted", "sv"])
        shutil.rmtree(cat)
    if ctas_shapes[0][1:] != ctas_shapes[1][1:]:
        sys.exit(f"CTAS file/RG count non-deterministic: {ctas_shapes}")

    q_pb = f"select grp_sorted, part, sum(v) as sv from {BASE} group by grp_sorted, part"
    pb_shapes = []
    for rep in range(2):
        pb_dir = f"{W}/pb_det_{rep}"
        run_ib(f"copy ({q_pb}) to '{pb_dir}' (format parquet, partition_by (part), row_group_size 5000)", workers=16)
        pb_shapes.append(file_shape(f"{pb_dir}/**/*.parquet"))
        if rep == 0:
            compare_parquet("partby_det", f"read_parquet('{pb_dir}/**/*.parquet', hive_partitioning=true)", q_pb, ["grp_sorted", "part", "sv"])
        shutil.rmtree(pb_dir)
    if pb_shapes[0] != pb_shapes[1]:
        sys.exit(f"PARTITION_BY non-deterministic: {pb_shapes}")

    # Files sorted by the key in small row groups: groups that go on in the next row group are kept apart, texts included.
    inp = f"{W}/sorted_in.parquet"
    D.execute(f"copy (select (r / 2)::bigint as k, 't' || (r % 53) as t, r % 11 as v from range(120000) x(r)) to '{inp}' (row_group_size 20000)")
    for workers in (1, 4):
        q_st = f"select k, count(*) as n, max(t) as hi, min(t) as lo, max(v) as v from '{inp}' group by k"
        out_st = f"{W}/sorted_texts.parquet"
        run_ib(f"copy ({q_st}) to '{out_st}' (row_group_size 5000)", workers=workers)
        compare_parquet("sorted_texts", f"read_parquet('{out_st}')", q_st, ["k", "n", "hi", "lo", "v"])
        os.remove(out_st)
    os.remove(inp)

    # Unsorted grouping under --memory 200 (light spill on small data, 16 workers).
    out_sp = f"{W}/unsorted_mem200.parquet"
    q_sp = f"select k1, kt, sum(v) as sv, min(sv) as ms from {BASE} group by k1, kt"
    run_ib(f"copy ({q_sp}) to '{out_sp}' (row_group_size 5000)", workers=16, memory=200)
    compare_parquet("unsorted_mem200", f"read_parquet('{out_sp}')", q_sp, ["k1", "kt", "sv", "ms"])
    os.remove(out_sp)

    # ---- Type-widening restart (SUM(BIGINT) > 64-bit, DECIMAL sum > 18 digits) ----
    wide_sql = """
        select k, sum(big) as sb, sum(dec_v) as sd
        from (
            select i % 4000 as k,
                   case when i % 4000 = 3999 then 9000000000000000000::bigint else (i % 10)::bigint end as big,
                   case when i % 4000 = 3999 then 9000000000000000.00::decimal(18, 2) else 1.25::decimal(18, 2) end as dec_v
            from range(16000) r(i)
        ) t group by k
    """
    for mode, opts, glob_pat in [
        ("wide_1file", "(row_group_size 500)", f"{W}/wide1.parquet"),
        ("wide_pto", "(format parquet, per_thread_output, row_group_size 500)", f"{W}/wide_pto/*.parquet"),
    ]:
        target = f"{W}/wide1.parquet" if mode == "wide_1file" else f"{W}/wide_pto"
        run_ib(f"copy ({wide_sql}) to '{target}' {opts}", workers=4)
        compare_parquet(mode, f"read_parquet('{glob_pat}')", wide_sql, ["k", "sb", "sd"])
        if os.path.isdir(target):
            shutil.rmtree(target)
        else:
            os.remove(target)

    # ---- Failed and repeated statements cleanup ----
    bad_file = f"{W}/should_not_exist.parquet"
    run_ib(
        f"copy (select i % 3000 as k, cast(case when i % 3000 = 2500 then 'bad' else '1' end as int) as x from range(6000) r(i) group by 1) to '{bad_file}' (row_group_size 500)",
        workers=4,
        expect_fail=True,
    )
    if os.path.exists(bad_file):
        sys.exit(f"Failed grouped COPY left stray file: {bad_file}")
    # Repeat good query right after in same folder catalog.
    cat_rep = f"{W}/cat_rep"
    os.mkdir(cat_rep)
    run_ib(
        f"create table bad_t as select i % 3000 as k, cast(case when i % 3000 = 2500 then 'bad' else '1' end as int) as x from range(6000) r(i) group by 1",
        workers=4,
        folder=cat_rep,
        expect_fail=True,
    )
    ok_q = f"select grp_sorted, sum(v) as sv from {BASE} group by grp_sorted"
    run_ib(f"create table ok_t as {ok_q}", workers=4, folder=cat_rep)
    compare_parquet("repeat_after_fail", f"read_parquet('{cat_rep}/ok_t/data/*.parquet')", ok_q, ["grp_sorted", "sv"])
    shutil.rmtree(cat_rep)

    # ---- Many small files vs few large files (COPY + Iceberg CTAS/INSERT) ----
    small_q = f"select grp_sorted, sum(v) as sv, min(sv) as ms from {BASE} group by grp_sorted"
    sm_shapes = []
    for rep in range(2):
        sm_dir = f"{W}/small_copy_{rep}"
        run_ib(f"copy ({small_q}) to '{sm_dir}' (format parquet, row_group_size 5000, file_size_bytes '64KB')", workers=4)
        sm_shapes.append(file_shape(f"{sm_dir}/*.parquet"))
        if rep == 0:
            compare_parquet("many_small_copy", f"read_parquet('{sm_dir}/*.parquet')", small_q, ["grp_sorted", "sv", "ms"])
        shutil.rmtree(sm_dir)
    if sm_shapes[0] != sm_shapes[1] or sm_shapes[0][1] < 3:
        sys.exit(f"Many small COPY files unexpected/non-deterministic: {sm_shapes}")

    cat_sm = f"{W}/cat_small"
    os.mkdir(cat_sm)
    small_ice_q = f"select sk as grp_sorted, sum(v) as sv, md5(sk::varchar) as ms from {BIG2M} where sk < 600000 group by sk"
    run_ib(
        f"create table t_small with ('write.target-file-size-bytes' = '262144') as {small_ice_q}",
        workers=4,
        folder=cat_sm,
    )
    f_before = file_shape(f"{cat_sm}/t_small/data/*.parquet")
    if f_before[1] < 2:
        sys.exit(f"Expected multiple small Iceberg files, got {f_before}")
    compare_parquet("many_small_ctas", f"read_parquet('{cat_sm}/t_small/data/*.parquet')", small_ice_q, ["grp_sorted", "sv", "ms"])
    ins_q = f"select grp_sorted + 2000000 as grp_sorted, sum(v) as sv, max(sv) as ms from {BASE} group by grp_sorted having sum(v) > 500"
    run_ib(f"insert into t_small {ins_q}", workers=4, folder=cat_sm)
    compare_parquet("many_small_insert", f"read_parquet('{cat_sm}/t_small/data/*.parquet')", f"{small_ice_q} union all {ins_q}", ["grp_sorted", "sv", "ms"])
    shutil.rmtree(cat_sm)
    os.remove(f"{W}/src/big2m.parquet")

    # ---- Statements that must keep their non-streamed path (ORDER BY, LIMIT, DISTINCT ON, window) ----
    for tag, q, cols in [
        ("order_by", f"select k2, sum(v) as sv from {BASE} group by k2 order by k2 nulls last", ["k2", "sv"]),
        ("limit", f"select grp_sorted, sum(v) as sv from {BASE} group by grp_sorted order by grp_sorted limit 250", ["grp_sorted", "sv"]),
        ("distinct_on", f"select distinct on (part) part, k2, sum(v) as sv from {BASE} group by part, k2 order by part, sv desc nulls last, k2 nulls last", ["part", "k2", "sv"]),
        ("window_over_group", f"select k2, sum(v) as sv, row_number() over (order by k2 nulls last) as rn from {BASE} group by k2", ["k2", "sv", "rn"]),
    ]:
        out = f"{W}/keep_{tag}.parquet"
        run_ib(f"copy ({q}) to '{out}' (row_group_size 100)", workers=4)
        compare_parquet(f"keep_{tag}", f"read_parquet('{out}')", q, cols)
        os.remove(out)

    # ---- Randomized rounds: 1..4 keys, 1..60k groups, texts, NULLs, nested, DISTINCT aggs, list(), HAVING, computed, COPY/CTAS/INSERT ----
    key_pool = [
        ("grp_sorted", "grp_sorted"),
        ("k1", "k1"),
        ("k2", "k2"),
        ("kt", "kt"),
        ("part", "part"),
        ("st", "st"),
        ("one_g", "1::int"),
    ]
    for rnd in range(ROUNDS):
        workers = C([1, 4, 16])
        mem = C([None, None, 200])
        nk = C([1, 1, 2, 3, 4])
        # Pick distinct key expressions.
        if rnd == 0:
            chosen = [("one_g", "1::int")]  # 1 group
        elif rnd == 1:
            chosen = [("grp_sorted", "grp_sorted"), ("kt", "kt"), ("k2", "k2"), ("part", "part")]  # 4 keys
        else:
            chosen = R.sample(key_pool[:6], nk)
        sel_keys = ", ".join(f"{expr} as gk{i}" for i, (_, expr) in enumerate(chosen))
        grp_by = ", ".join(str(i + 1) for i in range(len(chosen)))
        cols = [f"gk{i}" for i in range(len(chosen))]

        aggs = []
        agg_kind = C(["plain", "distinct", "list", "nested", "computed"])
        if agg_kind == "plain":
            aggs += ["count(*) as c", "sum(v) as sv", "min(sv) as mns", "max(dec_v) as mxd"]
            cols += ["c", "sv", "mns", "mxd"]
        elif agg_kind == "distinct":
            aggs += ["count(distinct k2) as cd", "sum(distinct v) as sd", "count(distinct sv) as cds"]
            cols += ["cd", "sd", "cds"]
        elif agg_kind == "list":
            aggs += ["list(v order by id) as lv", "count(*) as c"]
            cols += ["lv", "c"]
        elif agg_kind == "nested":
            aggs += ["any_value(st) filter (where st is not null) is not null as has_st", "count(arr) as ca", "sum(v) as sv"]
            cols += ["has_st", "ca", "sv"]
        else:
            aggs += ["(coalesce(sum(v), 0) * 2 + count(*)) as comp", "coalesce(min(sv), 'none') || '_x' as comp_s"]
            cols += ["comp", "comp_s"]

        having = C(["", "", " having count(*) >= 2", " having sum(v) > 200", " having count(*) > 0 and coalesce(sum(v), 0) >= 0"])
        q = f"select {sel_keys}, {', '.join(aggs)} from {BASE} group by {grp_by}{having}"

        # Choose output sink (CSV only when no nested/list columns).
        has_nested = any(name in ("st",) for name, _ in chosen) or agg_kind == "list"
        sink_opts = ["parquet", "pto", "ctas", "insert"]
        if not has_nested:
            sink_opts.append("csv")
        if any(name == "part" for name, _ in chosen) and not has_nested:
            sink_opts.append("partby")
        sink = C(sink_opts)
        rg = C([500, 2000, 122880])
        out = f"{W}/r{rnd}"

        if sink == "parquet":
            pfile = f"{out}.parquet"
            run_ib(f"copy ({q}) to '{pfile}' (row_group_size {rg})", workers=workers, memory=mem)
            compare_parquet(f"r{rnd}_pq_w{workers}_m{mem}", f"read_parquet('{pfile}')", q, cols)
            s1 = file_shape(pfile)
            os.remove(pfile)
            if rnd % 4 == 0:
                pfile2 = f"{out}_rep.parquet"
                run_ib(f"copy ({q}) to '{pfile2}' (row_group_size {rg})", workers=workers, memory=mem)
                s2 = file_shape(pfile2)
                os.remove(pfile2)
                if s1[1:] != s2[1:]:
                    sys.exit(f"r{rnd} parquet RG count non-deterministic: {s1} vs {s2}")
        elif sink == "pto":
            run_ib(f"copy ({q}) to '{out}' (format parquet, per_thread_output, row_group_size {rg})", workers=workers, memory=mem)
            if glob.glob(f"{out}/*.parquet"):
                compare_parquet(f"r{rnd}_pto_w{workers}_m{mem}", f"read_parquet('{out}/*.parquet')", q, cols)
            else:
                want_n = D.execute(f"select count(*) from ({q}) q").fetchone()[0]
                if want_n != 0:
                    sys.exit(f"r{rnd} PTO produced 0 files for {want_n} rows")
                checked += 1
            shutil.rmtree(out, ignore_errors=True)
        elif sink == "partby":
            pidx = [i for i, (n, _) in enumerate(chosen) if n == "part"][0]
            pcol = f"gk{pidx}"
            run_ib(f"copy ({q}) to '{out}' (format parquet, partition_by ({pcol}), write_partition_columns true, row_group_size {rg})", workers=workers, memory=mem)
            files = glob.glob(f"{out}/**/*.parquet", recursive=True)
            if files:
                compare_parquet(f"r{rnd}_pb_w{workers}_m{mem}", f"read_parquet('{out}/**/*.parquet', hive_partitioning=false)", q, cols)
            else:
                want_n = D.execute(f"select count(*) from ({q}) q").fetchone()[0]
                if want_n != 0:
                    sys.exit(f"r{rnd} PARTITION_BY produced 0 files for {want_n} rows")
                checked += 1
            shutil.rmtree(out, ignore_errors=True)
        elif sink == "csv":
            cfile = f"{out}.csv"
            run_ib(f"copy ({q}) to '{cfile}' (format csv, header, row_group_size {rg})", workers=workers, memory=mem)
            compare_csv(f"r{rnd}_csv_w{workers}_m{mem}", cfile, q, cols)
            os.remove(cfile)
        elif sink == "ctas":
            os.mkdir(out)
            run_ib(f"create table t as {q}", workers=workers, memory=mem, folder=out)
            files = glob.glob(f"{out}/t/data/*.parquet")
            if files:
                compare_parquet(f"r{rnd}_ctas_w{workers}_m{mem}", f"read_parquet('{out}/t/data/*.parquet')", q, cols)
            else:
                want_n = D.execute(f"select count(*) from ({q}) q").fetchone()[0]
                if want_n != 0:
                    sys.exit(f"r{rnd} CTAS produced 0 files for {want_n} rows")
                checked += 1
            shutil.rmtree(out, ignore_errors=True)
        else:
            os.mkdir(out)
            run_ib(f"create table t as select * from ({q}) q where false", workers=workers, folder=out)
            run_ib(f"insert into t {q}", workers=workers, memory=mem, folder=out)
            files = glob.glob(f"{out}/t/data/*.parquet")
            if files:
                compare_parquet(f"r{rnd}_ins_w{workers}_m{mem}", f"read_parquet('{out}/t/data/*.parquet')", q, cols)
            else:
                want_n = D.execute(f"select count(*) from ({q}) q").fetchone()[0]
                if want_n != 0:
                    sys.exit(f"r{rnd} INSERT produced 0 files for {want_n} rows")
                checked += 1
            shutil.rmtree(out, ignore_errors=True)

    dt = time.perf_counter() - t0
    print(f"ok: {checked} grouped write checks passed (seed={SEED}, rounds={ROUNDS}) in {dt:.1f}s")
finally:
    shutil.rmtree(W, ignore_errors=True)
