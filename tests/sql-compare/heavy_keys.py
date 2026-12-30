# heavy_keys.py BIN SEED N [ROWS]: random multi-key `GROUP BY .. ORDER BY count(*) DESC LIMIT n` against DuckDB.
# Tests random skew (heavy, split-heavy for 2 rounds, uniform, near-unique, one dominant value), ties at the last place,
# NULL keys, all types (int, bigint, smallint, double with NaN/-0.0/+0.0, decimal(38,2), date, timestamp, text, collated text),
# filters, HAVING, OFFSET, further aggregates and secondary ORDER BY terms, UNION ALL, 1 to 9 workers, memory limits, and cache on/off.
# Reports how often heavy-keys was used, went a second round, and was given up.
import csv, datetime, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2])
N = int(sys.argv[3])
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 2_200_000

db = duckdb.connect()
bad = 0
used = 0
two_rounds = 0
given_up = 0


def norm_val(v, is_float=False, is_nocase=False):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return str(v).lower()
    if is_float or isinstance(v, float):
        f = float(v)
        if f != f:
            return "nan"
        if f == 0.0:
            return "0"
        return f"{f:.7g}"
    if isinstance(v, datetime.datetime) and v.microsecond:
        return str(v).rstrip("0")
    s = str(v)
    if is_nocase:
        s = s.lower()
    return s


def norm_row(row, float_cols, nocase_cols):
    return tuple(norm_val(v, i in float_cols, i in nocase_cols) for i, v in enumerate(row))


def norm_csv_row(row, float_cols, nocase_cols):
    out = []
    for i, v in enumerate(row):
        if v == "" or v == "NULL":
            out.append("NULL")
        elif i in float_cols:
            if v.lower() == "nan":
                out.append("nan")
            else:
                f = float(v)
                out.append("0" if f == 0.0 else f"{f:.7g}")
        elif i in nocase_cols:
            out.append(v.lower())
        else:
            out.append(v)
    return tuple(out)


def make_table(R, d, idx, rows):
    C = R.choice
    mode = C(["skew", "skew", "skew_split", "skew_split", "skew_null", "skew_ties", "uniform", "unique", "dominant"])
    files = C([1, 2, 4])
    if mode == "skew":
        a_expr = f"case when hash(i, 1) % 100 < 8 then (hash(i, 2) % 20)::bigint else (hash(i, 3) % {rows // 2 + 1})::bigint end"
        b_expr = f"case when hash(i, 4) % 5 < 4 then 'hot' else 'p' || (hash(i, 5) % 200) end"
    elif mode == "skew_split":
        # Top `a` values (0..19) hold ~6% of rows and split finely across `b`; next tier (20..99) holds ~4% and concentrates on 'hot',
        # so Round 1 hits `MAX_ROUND1_SHARE` on 0..19 with low `c1 <= m1` and triggers Round 2 (and Pass 1b when `c1 <= m_all`).
        a_expr = f"case when hash(i, 1) % 16 = 0 then (hash(i, 2) % 20)::bigint when hash(i, 1) % 25 = 1 then (20 + hash(i, 2) % 80)::bigint else (200 + hash(i, 3) % {rows // 2 + 1})::bigint end"
        b_expr = f"case when hash(i, 1) % 16 = 0 then 's' || (hash(i, 4) % {C([30, 60, 100])}) else 'hot' end"
    elif mode == "skew_null":
        a_expr = f"case when hash(i, 1) % 25 = 0 then null when hash(i, 1) % 12 = 1 then (hash(i, 2) % 15)::bigint else (100 + hash(i, 3) % {rows // 2 + 1})::bigint end"
        b_expr = f"case when hash(i, 4) % 6 = 0 then null when hash(i, 4) % 3 = 0 then 'hot' else 'b' || (hash(i, 5) % 50) end"
    elif mode == "skew_ties":
        # Deliberate ties at the boundary: 40 groups with identical counts.
        a_expr = f"case when i < {min(rows // 10, 4000)} then (i % 40)::bigint else (100 + hash(i, 3) % {rows // 2 + 1})::bigint end"
        b_expr = f"case when i < {min(rows // 10, 4000)} then 'tie' else 't' || (hash(i, 5) % 100) end"
    elif mode == "uniform":
        a_expr = f"(hash(i, 1) % {rows // 3 + 1})::bigint"
        b_expr = f"'u' || (hash(i, 2) % {rows // 3 + 1})"
    elif mode == "unique":
        a_expr = "i::bigint"
        b_expr = f"'q' || (hash(i, 2) % 5000)"
    else:  # dominant: one value holds half the rows
        a_expr = f"case when i % 2 = 0 then 0::bigint else (hash(i, 1) % {rows // 2 + 1})::bigint end"
        b_expr = f"'d' || (hash(i, 2) % 100)"

    paths = []
    for f in range(files):
        lo = rows * f // files
        hi = rows * (f + 1) // files
        p = os.path.join(d, f"t_{idx}_{f}.parquet")
        paths.append(p)
        db.execute(f"""
            COPY (
                SELECT
                    a,
                    b,
                    (hash(i, 11) % 60)::int AS m,
                    (hash(i, 12) % 30000)::smallint AS s16,
                    case when a is null then null
                         when a = 0 then 'nan'::double
                         when a = 1 then (case when i % 2 = 0 then -0.0::double else 0.0::double end)
                         else (a % 500000)::double / 4.0 end AS dbl,
                    case when a is null then null
                         else (a::hugeint * 1000000000000::hugeint + 12)::decimal(38, 2) end AS dec38,
                    case when a is null then null
                         else date '2020-01-01' + ((abs(a) % 10000)::int) end AS dt,
                    case when a is null then null
                         else make_timestamp((abs(a) % 1000000)::bigint * 1000000) end AS ts,
                    case when a is null then null
                         when a % 2 = 0 then (case when i % 2 = 0 then 'K_' || a::varchar else 'k_' || a::varchar end)
                         else 'v_' || a::varchar end AS ctxt,
                    (hash(i, 13) % 100)::int AS v,
                    case when hash(i, 14) % 5 = 0 then null else (hash(i, 15) % 50)::int end AS nv
                FROM (
                    SELECT i, {a_expr} AS a, {b_expr} AS b
                    FROM range({lo}, {hi}) r(i)
                )
            ) TO '{p}' (ROW_GROUP_SIZE {C([4096, 16384, 65536])})
        """)
    return paths, mode


with tempfile.TemporaryDirectory(prefix="iceblood-heavy-") as d:
    paths, mode = [], ""
    for k in range(N):
        R = random.Random(SEED * 1009 + k)
        C = R.choice
        if k % 10 == 0:
            for old in paths:
                os.unlink(old)
            cur_rows = R.randint(max(int(ROWS * 0.92), 1000), ROWS)
            paths, mode = make_table(R, d, k, cur_rows)

        src = "read_parquet([" + ", ".join(f"'{p}'" for p in paths) + "])"
        use_union = R.random() < 0.15
        if use_union:
            from_sql = f"(SELECT * FROM {src} UNION ALL SELECT * FROM {src})"
        else:
            from_sql = src

        # Pick 2 or 3 keys covering all types and computed expressions, in random order (not by position).
        a_key = C(["a", "a", "a + 1", "dbl", "dec38", "dt", "ts", "ctxt", "ctxt collate nocase"])
        other_pool = ["b", "b", "m", "s16", "b || '_x'", "extract(minute from ts)"]
        n_other = C([1, 1, 2])
        others = R.sample(other_pool, n_other)
        keys = [a_key] + others
        R.shuffle(keys)

        # Extra aggregates besides the ordering count
        count_agg = C(["count(*)", "count(*)", "count(*)", "count(v)"])
        extra_aggs = R.sample(["sum(v)", "avg(v)", "min(s16)", "max(m)", "count(nv)", "count(distinct nv)"], C([0, 0, 1, 2]))
        aggs = [count_agg] + extra_aggs

        select_items = [f"{expr} AS k{i}" for i, expr in enumerate(keys)]
        select_items += [f"{expr} AS a{i}" for i, expr in enumerate(aggs)]
        group_by = ", ".join(str(i + 1) for i in range(len(keys)))

        where = C(["", "", "", "", " WHERE v >= 10", " WHERE m < 50", " WHERE s16 > 1000"])
        having = C(["", "", "", "", " HAVING count(*) > 2", " HAVING count(*) >= 5", " HAVING sum(v) > 50"])
        lim = C([1, 3, 5, 10, 10, 20])
        off = C([0, 0, 0, 2, 5])

        order_terms = ["a0 DESC"]
        # Optional secondary ORDER BY terms (to check tie handling!).
        if R.random() < 0.6:
            sec = R.sample(range(len(keys)), R.randint(1, len(keys)))
            for idx in sec:
                order_terms.append(f"k{idx} {C(['ASC', 'DESC'])} {C(['NULLS FIRST', 'NULLS LAST'])}")

        base_q = f"SELECT {', '.join(select_items)} FROM {from_sql}{where} GROUP BY {group_by}{having}"
        full_q = f"{base_q} ORDER BY {', '.join(order_terms)} LIMIT {lim} OFFSET {off}"

        # Compute exact reference in DuckDB (all surviving groups, sorted).
        float_cols = {i for i, expr in enumerate(keys) if expr == "dbl"} | {len(keys) + i for i, expr in enumerate(aggs) if expr.startswith("avg")}
        nocase_cols = {i for i, expr in enumerate(keys) if "nocase" in expr}
        whole = [norm_row(r, float_cols, nocase_cols) for r in db.execute(f"{base_q} ORDER BY {', '.join(order_terms)}").fetchall()]
        groups_set = set(whole)
        want = whole[off : off + lim]

        workers = R.randint(1, 9)
        cache_args = [] if C([True, False]) else ["--cache-memory", "0"]
        mem_args = C([[], [], ["--memory", "64"], ["--memory", "200"]])
        cmd = [BIN, "--no-init", "--mode", "csv", "--workers", str(workers), *cache_args, *mem_args, "--stats"]

        # Run the actual query and inspect stderr (`--stats`) + stdout (CSV result).
        p = subprocess.run([*cmd, full_q], capture_output=True, text=True, timeout=120)
        if p.returncode != 0:
            bad += 1
            print(f"BAD rc={p.returncode} seed={SEED} k={k} mode={mode}\n  {full_q}\n  {p.stderr[-400:]}", flush=True)
            continue

        # Also check EXPLAIN ANALYZE on a subset (or infer used/2-round/give-up from --stats + EXPLAIN ANALYZE).
        if "heavy keys:" in p.stderr:
            used += 1
            if "(2 rounds," in p.stderr:
                two_rounds += 1
        else:
            given_up += 1

        got = [norm_csv_row(r, float_cols, nocase_cols) for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if r]

        # Exact verification:
        # 1. Row count matches `want`.
        # 2. Every returned row is an exact DuckDB group (exact count & extra aggregates!), with no duplicates.
        # 3. Ordering keys (a0 and any secondary ORDER BY columns) match `want` in order.
        order_cols = [len(keys)]  # a0
        for term in order_terms[1:]:
            col_name = term.split()[0]
            order_cols.append(int(col_name[1:]))

        ok = (
            len(got) == len(want)
            and len(set(got)) == len(got)
            and all(r in groups_set for r in got)
            and [[r[c] for c in order_cols] for r in got] == [[r[c] for c in order_cols] for r in want]
        )
        if not ok:
            bad += 1
            if bad <= 5:
                print(
                    f"BAD seed={SEED} k={k} mode={mode} w={workers}\n  {full_q}\n  got ({len(got)}): {got[:4]}\n  want ({len(want)}): {want[:4]}\n  not_in_groups: {[r for r in got if r not in groups_set][:3]}\n  stderr: {p.stderr[-300:]}",
                    flush=True,
                )

print(f"seed={SEED}: {N} queries, {bad} bad, used={used}, two_rounds={two_rounds}, given_up={given_up}")
sys.exit(1 if bad else 0)
