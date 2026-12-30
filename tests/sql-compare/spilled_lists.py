# Differential test of UNNEST spilling and parallel expansion: random list sources (range, Parquet list columns,
# string_split, lists of lists/structs, multiple lists), outer texts in keys/outputs/aggregates, WITH ORDINALITY,
# outer joins with empty/NULL lists, NULL elements, joins before/after UNNEST, window functions, GROUPING SETS,
# arg_max, list(), and source-order verification for COPY under tight and wide --memory limits across 1..18 workers.
# Usage: spilled_lists.py BIN SEED COUNT [ROWS]
import sys, os, re, random, subprocess, tempfile, csv, io, duckdb

B = sys.argv[1]
seed = int(sys.argv[2])
N = int(sys.argv[3])
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 12

R = random.Random(seed)
C = R.choice

def parse_bytes(s):
    m = re.match(r"([\d,.]+)\s*(bytes|KB|MB|GB)", s.strip())
    if not m: return 0
    v = float(m.group(1).replace(",", ""))
    u = {"bytes": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9}[m.group(2)]
    return v * u

def parse_spill(explain_out):
    written = peak = 0
    for line in explain_out.splitlines():
        m = re.search(r"([\d,.]+\s*(?:bytes|KB|MB|GB)) at most in tables and groups", line)
        if m: peak = parse_bytes(m.group(1))
        m = re.search(r"([\d,.]+\s*(?:bytes|KB|MB|GB)) written to temporary files", line)
        if m: written = parse_bytes(m.group(1))
    return written, peak

def norm(v):
    if v is None or v == "NULL": return "NULL"
    if isinstance(v, bool): return str(v).lower()
    if isinstance(v, float): return "%.9g" % v
    if isinstance(v, list):
        return "[" + ", ".join(norm_list_elem(x) for x in v) + "]"
    try:
        if isinstance(v, str) and v != "" and re.match(r"^-?\d+\.\d+$", v):
            return "%.9g" % float(v)
    except (ValueError, TypeError):
        pass
    return str(v)

def norm_list_elem(x):
    if x is None: return "NULL"
    if isinstance(x, str): return x
    return norm(x)

def run_ib(args, q):
    return subprocess.run([B, *args, q], capture_output=True, text=True)

def read_csv_rows(text):
    rows = list(csv.reader(io.StringIO(text)))
    return [[norm(v) for v in (r or [""])] for r in rows[1:]]

with tempfile.TemporaryDirectory(prefix="iceblood-spilled-lists-") as d:
    c = duckdb.connect()
    # Scale list lengths so 1 single scan batch (<= 4096 rows) still crosses SPREAD_CHECK (65536) on normal builds
    # and crosses SPREAD_CHECK (128) on tiny builds when ROWS is small.
    base_len = max(250, min(14000, 140000 // max(ROWS, 1)))
    short_len = max(120, base_len // 2)
    split_len = max(200, min(9000, 100000 // max(ROWS, 1)))

    # Single-row-group Parquet tables so every scan of `t` is ONE batch.
    c.execute(f"""
        COPY (
            SELECT
                i AS id,
                i % 3 AS g,
                CASE WHEN i % 5 = 0 THEN NULL ELSE 'outer_' || CAST(i AS VARCHAR) || '_' || repeat('x', (i % 9) + 1) END AS s,
                CASE
                    WHEN i % 7 = 0 THEN NULL
                    WHEN i % 7 = 1 THEN []::BIGINT[]
                    ELSE list_transform(range({base_len} + (i % 5)), lambda x: CASE WHEN x % 19 = 0 THEN NULL ELSE x END)
                END AS xs,
                CASE
                    WHEN i % 6 = 0 THEN NULL
                    WHEN i % 6 = 1 THEN []::VARCHAR[]
                    ELSE list_transform(range({short_len} + (i % 4)), lambda x: CASE WHEN x % 17 = 0 THEN NULL ELSE 'v_' || CAST(i AS VARCHAR) || '_' || CAST(x AS VARCHAR) END)
                END AS ss,
                CASE
                    WHEN i % 8 = 0 THEN []::STRUCT(a BIGINT, t VARCHAR)[]
                    ELSE list_transform(range({short_len} + (i % 3)), lambda x: {{'a': x, 't': CASE WHEN x % 11 = 0 THEN NULL ELSE 'st_' || CAST(x % 23 AS VARCHAR) END}})
                END AS st,
                CASE
                    WHEN i % 6 = 0 THEN NULL
                    ELSE string_agg(CAST(e AS VARCHAR), ',')
                END AS csv
            FROM range({ROWS}) r(i)
            CROSS JOIN LATERAL (SELECT e FROM range({split_len} + (i % 3)) g(e))
            GROUP BY i
            ORDER BY i
        ) TO '{d}/t.parquet' (FORMAT PARQUET, ROW_GROUP_SIZE 100000)
    """)
    c.execute(f"""
        COPY (
            SELECT i AS id, i % 4 AS k, 'side_' || CAST(i AS VARCHAR) AS side_s
            FROM range({max(4, ROWS)}) r(i)
            WHERE i % 3 != 2
        ) TO '{d}/side.parquet' (FORMAT PARQUET, ROW_GROUP_SIZE 100000)
    """)
    c.execute(f"""
        COPY (
            SELECT
                i AS id,
                'nest_' || CAST(i AS VARCHAR) AS s,
                list_transform(range(60), lambda x: range({max(80, base_len // 40)} + (x % 3))) AS ll
            FROM range({max(3, min(ROWS, 8))}) r(i)
        ) TO '{d}/nested.parquet' (FORMAT PARQUET, ROW_GROUP_SIZE 100000)
    """)
    # Two-list table (~3,500 rows x ~80 elements on release, scaled when ROWS < 8) so side-by-side SELECT unnest(xs), unnest(ss)
    # exceeds aside_cap at both --memory 8 and --memory 32 even with one list unread, exercising slice_list_tree + take_slots_names.
    pair_rows = 3500 if ROWS >= 8 else 300
    c.execute(f"""
        COPY (
            SELECT
                i AS id,
                i % 8 AS g,
                CASE WHEN i % 9 = 0 THEN NULL WHEN i % 9 = 1 THEN []::BIGINT[] ELSE range(75 + (i % 11)) END AS xs,
                CASE WHEN i % 10 = 0 THEN NULL WHEN i % 10 = 1 THEN []::VARCHAR[] ELSE list_transform(range(70 + (i % 13)), lambda x: CASE WHEN x % 17 = 0 THEN NULL ELSE 'p_' || CAST(x % 40 AS VARCHAR) END) END AS ss
            FROM range({pair_rows}) r(i)
        ) TO '{d}/pair.parquet' (FORMAT PARQUET, ROW_GROUP_SIZE 100000)
    """)
    T = f"'{d}/t.parquet'"
    SIDE = f"'{d}/side.parquet'"
    NESTED = f"'{d}/nested.parquet'"
    PAIR = f"'{d}/pair.parquet'"

    def ujoin(join_kw, expr):
        return f"LEFT JOIN {expr} ON true" if join_kw == "LEFT JOIN" else f"CROSS JOIN {expr}"

    NUM_KINDS = 14

    def gen(idx):
        outer_expr = C([
            "t.s",
            "coalesce(t.s, 'nil') || ':' || cast(t.id as varchar)",
            "case when t.id % 4 = 0 then null else 'pfx_' || cast(t.id as varchar) || '_' || coalesce(t.s, 'z') end",
        ])
        kind = idx % NUM_KINDS if idx < NUM_KINDS else R.randrange(NUM_KINDS)
        # 0: GROUP BY over range(...) with outer computed text (full sorted rows or high-cardinality spill)
        if kind == 0:
            n_el = max(base_len, 10000) if ROWS >= 8 else base_len
            src = C([f"range({n_el})", f"range({n_el} + t.id % 3)"])
            if C([True, False]):
                # Full row-by-row sorted comparison (catches any wrong text in the middle)
                return ("full", f"""
                    SELECT {outer_expr} AS ok,
                           cast(t.id as varchar) || ':' || cast(u.j % 120 as varchar) AS ik,
                           count(*) AS c,
                           min(coalesce(t.s, 'nil') || '#' || cast(u.j as varchar)) AS mn,
                           max(coalesce(t.s, 'nil') || '#' || cast(u.j as varchar)) AS mx
                    FROM {T} t, unnest({src}) AS u(j)
                    GROUP BY 1, 2
                """)
            rollup = C(["", "", "rollup"])
            grp = "rollup (1, 2)" if rollup else "1, 2"
            return ("group", f"""
                SELECT count(*), sum(c), min(ok), max(ok), min(ik), max(ik), min(mx), max(mx), sum(coalesce(length(ok), 0) * (c + 1))
                FROM (
                    SELECT {outer_expr} AS ok,
                           cast(t.id as varchar) || ':' || cast(u.j as varchar) AS ik,
                           count(*) AS c,
                           max({outer_expr}) AS mx
                    FROM {T} t, unnest({src}) AS u(j)
                    GROUP BY {grp}
                )
            """)
        # 1: GROUP BY over Parquet list column (xs or ss) with NULLs, empty lists, outer texts, WITH ORDINALITY
        if kind == 1:
            col = C(["t.xs", "t.ss"])
            join_kw = C(["CROSS JOIN", "LEFT JOIN"])
            ord_sql = C(["", " WITH ORDINALITY"])
            u_cols = "u(v, pos)" if ord_sql else "u(v)"
            if C([True, False]):
                # Full sorted comparison of every row (modulo stride to keep output ~2k rows while expanding full batch)
                mod_cond = "u.pos IS NULL OR u.pos % 29 = 0" if ord_sql else "u.v IS NULL OR length(cast(u.v as varchar)) <= 2 OR hash(u.v) % 29 = 0"
                pos_sel = "u.pos" if ord_sql else "NULL::BIGINT"
                return ("full", f"""
                    SELECT t.id, {outer_expr} AS ok, cast(u.v as varchar) AS val, {pos_sel} AS pos,
                           coalesce({outer_expr}, 'N') || '|' || coalesce(cast(u.v as varchar), 'N') AS both_t
                    FROM {T} t {ujoin(join_kw, f'unnest({col}){ord_sql} AS {u_cols}')}
                    WHERE {mod_cond}
                """)
            extra = "coalesce(cast(u.pos as varchar), 'N')" if ord_sql else "coalesce(cast(u.v as varchar), 'N')"
            return ("group", f"""
                SELECT count(*), sum(c), min(ok), max(ok), min(ik), max(ik), min(mn), max(mx), sum(coalesce(length(ok), 0))
                FROM (
                    SELECT {outer_expr} AS ok,
                           cast(t.id as varchar) || '_' || {extra} AS ik,
                           count(*) AS c,
                           min({outer_expr}) AS mn,
                           max(cast(u.v as varchar)) AS mx
                    FROM {T} t {ujoin(join_kw, f'unnest({col}){ord_sql} AS {u_cols}')}
                    GROUP BY 1, 2
                )
            """)
        # 2: string_split with outer texts + COUNT(DISTINCT ...) or full sorted rows
        if kind == 2:
            join_kw = C(["CROSS JOIN", "LEFT JOIN"])
            if C([True, False]):
                return ("full", f"""
                    SELECT {outer_expr} AS ok,
                           cast(t.id as varchar) || '/' || coalesce(cast(cast(u.v as bigint) % 100 as varchar), 'NULL') AS ik,
                           count(*) AS c,
                           count(distinct {outer_expr}) AS cd,
                           min(u.v) AS mn_v,
                           max(u.v) AS mx_v
                    FROM {T} t {ujoin(join_kw, "unnest(string_split(t.csv, ',')) AS u(v)")}
                    GROUP BY 1, 2
                """)
            return ("group", f"""
                SELECT count(*), sum(c), sum(cd), min(ok), max(ok), min(ik), max(ik)
                FROM (
                    SELECT {outer_expr} AS ok,
                           cast(t.id as varchar) || '/' || coalesce(u.v, 'NULL') AS ik,
                           count(*) AS c,
                           count(distinct {outer_expr}) AS cd
                    FROM {T} t {ujoin(join_kw, "unnest(string_split(t.csv, ',')) AS u(v)")}
                    GROUP BY 1, 2
                )
            """)
        # 3: Single huge list without a table: unnest(range(N)) or single-row list expression
        if kind == 3:
            total = max(140000, base_len * ROWS) if ROWS >= 8 else max(4000, base_len * ROWS)
            if C([True, False]):
                return ("full", f"""
                    SELECT 'b_' || cast(u.j % 500 as varchar) AS k, count(*) AS c, min(u.j) AS mn, max(u.j) AS mx
                    FROM (SELECT range({total}) AS xs), unnest(xs) WITH ORDINALITY AS u(j, pos)
                    WHERE u.pos = u.j + 1
                    GROUP BY 1
                """)
            return ("group", f"""
                SELECT count(*), sum(c), min(k), max(k)
                FROM (
                    SELECT 'const_' || cast(u.j as varchar) AS k, count(*) AS c
                    FROM unnest(range({total})) AS u(j)
                    GROUP BY 1
                )
            """)
        # 4: List of structs unnested with outer texts (full sorted or summary)
        if kind == 4:
            join_kw = C(["CROSS JOIN", "LEFT JOIN"])
            if C([True, False]):
                return ("full", f"""
                    SELECT {outer_expr} AS ok,
                           cast(t.id as varchar) || '#' || coalesce(cast(u.x.a % 80 as varchar), 'N') AS k,
                           count(*) AS c,
                           min(u.x.t) AS mn_t,
                           max(u.x.t) AS mx_t
                    FROM {T} t {ujoin(join_kw, 'unnest(t.st) AS u(x)')}
                    GROUP BY 1, 2
                """)
            return ("group", f"""
                SELECT count(*), sum(c), min(ok), max(ok), min(k), max(k), min(st_t), max(st_t)
                FROM (
                    SELECT {outer_expr} AS ok,
                           cast(t.id as varchar) || '#' || coalesce(cast(u.x.a as varchar), 'N') AS k,
                           count(*) AS c,
                           max(u.x.t) AS st_t
                    FROM {T} t {ujoin(join_kw, 'unnest(t.st) AS u(x)')}
                    GROUP BY 1, 2
                )
            """)
        # 5: Multiple lists unnested side by side with outer texts (full sorted rows)
        if kind == 5:
            if C([True, False]):
                return ("full", f"""
                    SELECT id, ok, a, b
                    FROM (
                        SELECT t.id AS id, {outer_expr} AS ok, unnest(t.xs) AS a, unnest(t.ss) AS b
                        FROM {T} t
                    )
                    WHERE a IS NULL OR a % 37 = 0
                """)
            return ("group", f"""
                SELECT count(*), sum(c), min(ok), max(ok), min(k), max(k), min(mx_b), max(mx_b)
                FROM (
                    SELECT ok,
                           cast(id as varchar) || ':' || coalesce(cast(a as varchar), 'N') || ':' || coalesce(b, 'N') AS k,
                           count(*) AS c,
                           max(b) AS mx_b
                    FROM (
                        SELECT t.id AS id, {outer_expr} AS ok, unnest(t.xs) AS a, unnest(t.ss) AS b
                        FROM {T} t
                    )
                    GROUP BY 1, 2
                )
            """)
        # 6: UNNEST after/before JOIN (inner, left, self, semi, anti) with full sorted comparison
        if kind == 6:
            mode = C(["inner", "left", "self", "semi", "anti"])
            if mode == "inner":
                frm = f"{T} t JOIN {SIDE} side ON t.id = side.id, unnest(range({base_len} + t.id % 2)) AS u(j)"
                ot = "coalesce(t.s, 'n') || '+' || side.side_s"
            elif mode == "left":
                frm = f"{T} t LEFT JOIN {SIDE} side ON t.id = side.id, unnest(range({base_len} + t.id % 2)) AS u(j)"
                ot = "coalesce(t.s, 'n') || '+' || coalesce(side.side_s, 'm')"
            elif mode == "self":
                frm = f"{T} t JOIN {T} AS t2 ON t.id = t2.id, unnest(range({base_len} + t.id % 2)) AS u(j)"
                ot = "coalesce(t.s, 'n') || '|' || coalesce(t2.s, 'n')"
            elif mode == "semi":
                frm = f"{T} t, unnest(range({base_len} + t.id % 2)) AS u(j) WHERE EXISTS (SELECT 1 FROM {SIDE} side WHERE side.id = t.id)"
                ot = outer_expr
            else:
                frm = f"{T} t, unnest(range({base_len} + t.id % 2)) AS u(j) WHERE NOT EXISTS (SELECT 1 FROM {SIDE} side WHERE side.id = t.id)"
                ot = outer_expr
            if C([True, False]):
                return ("full", f"""
                    SELECT {ot} AS ok,
                           cast(t.id as varchar) || ':' || cast(u.j % 100 as varchar) AS ik,
                           count(*) AS c,
                           sum(u.j) AS sj
                    FROM {frm}
                    GROUP BY 1, 2
                """)
            return ("group", f"""
                SELECT count(*), sum(c), min(ok), max(ok), min(ik), max(ik)
                FROM (
                    SELECT {ot} AS ok,
                           cast(t.id as varchar) || ':' || cast(u.j as varchar) AS ik,
                           count(*) AS c
                    FROM {frm}
                    GROUP BY 1, 2
                )
            """)
        # 7: Nested UNNEST (list of lists)
        if kind == 7:
            if C([True, False]):
                return ("full", f"""
                    SELECT nested.id, nested.s || '_' || cast(nested.id as varchar) AS ok, u1.pos, count(*) AS c, sum(u2.v) AS sv
                    FROM {NESTED} nested, unnest(nested.ll) WITH ORDINALITY AS u1(sub, pos), unnest(u1.sub) AS u2(v)
                    GROUP BY 1, 2, 3
                """)
            return ("group", f"""
                SELECT count(*), sum(c), min(ok), max(ok), min(ik), max(ik)
                FROM (
                    SELECT nested.s || '_' || cast(nested.id as varchar) AS ok,
                           cast(nested.id as varchar) || ':' || cast(u1.pos as varchar) || ':' || cast(u2.v as varchar) AS ik,
                           count(*) AS c
                    FROM {NESTED} nested, unnest(nested.ll) WITH ORDINALITY AS u1(sub, pos), unnest(u1.sub) AS u2(v)
                    GROUP BY 1, 2
                )
            """)
        # 8: Collect + ORDER BY / LIMIT (Top-N / Cutoff) and Quantile (.Retry(.Quantile))
        if kind == 8:
            if C([True, False]):
                return ("top", f"""
                    SELECT t.id, {outer_expr} AS ok, u.j, ({outer_expr} || '_' || cast(u.j as varchar)) AS full_t
                    FROM {T} t, unnest(range({base_len} + t.id % 2)) AS u(j)
                    ORDER BY u.j DESC, t.id ASC
                    LIMIT 40
                """)
            return ("full", f"""
                SELECT t.id, {outer_expr} AS ok, count(*), median(u.j), quantile_cont(u.j, 0.75)
                FROM {T} t, unnest(range({base_len} + t.id % 3)) AS u(j)
                GROUP BY 1, 2
            """)
        # 9: Ordered Outlet (COPY TO parquet) with constant range: verify ALL rows and strict source order
        if kind == 9:
            out_pq = f"{d}/copy_{idx}.parquet"
            return ("copy_const", (out_pq, outer_expr, f"""
                COPY (
                    SELECT t.id, {outer_expr} AS ok, u.j, coalesce(t.s, 'nil') || ':' || cast(u.j as varchar) AS full_t
                    FROM {T} t, unnest(range({base_len})) AS u(j)
                ) TO '{out_pq}' (FORMAT PARQUET)
            """))
        # 10: Window functions above UNNEST (full sorted comparison of every row)
        if kind == 10:
            src_kind = C(["range", "list", "split"])
            if src_kind == "range":
                base_q = f"SELECT t.id, {outer_expr} AS ok, u.j AS v, coalesce(t.s, 'n') || ':' || cast(u.j as varchar) AS lbl FROM {T} t, unnest(range({base_len} + t.id % 3)) AS u(j)"
            elif src_kind == "list":
                base_q = f"SELECT t.id, {outer_expr} AS ok, coalesce(u.v, -1) AS v, coalesce(t.s, 'n') || ':' || coalesce(cast(u.v as varchar), 'N') AS lbl FROM {T} t, unnest(t.xs) AS u(v)"
            else:
                base_q = f"SELECT t.id, {outer_expr} AS ok, cast(u.v as bigint) AS v, coalesce(t.s, 'n') || ':' || u.v AS lbl FROM {T} t, unnest(string_split(t.csv, ',')) AS u(v)"
            return ("full", f"""
                SELECT id, ok, v, rn, win_sum, prev_lbl
                FROM (
                    SELECT id, ok, v,
                           row_number() OVER (PARTITION BY id ORDER BY v) AS rn,
                           sum(v) OVER (PARTITION BY id ORDER BY v ROWS BETWEEN 2 PRECEDING AND 1 FOLLOWING) AS win_sum,
                           lag(lbl) OVER (PARTITION BY id ORDER BY v) AS prev_lbl
                    FROM ({base_q})
                )
                WHERE rn <= 15 OR rn % 47 = 0
            """)
        # 11: GROUPING SETS above UNNEST (full sorted comparison)
        if kind == 11:
            return ("full", f"""
                SELECT ok, bucket, grouping(ok) AS g_ok, grouping(bucket) AS g_b,
                       count(*) AS c, sum(j) AS sj, max(lbl) AS mx_lbl
                FROM (
                    SELECT {outer_expr} AS ok,
                           u.j % 17 AS bucket,
                           u.j AS j,
                           coalesce(t.s, 'nil') || ':' || cast(u.j as varchar) AS lbl
                    FROM {T} t, unnest(range({base_len} + t.id % 3)) AS u(j)
                )
                GROUP BY GROUPING SETS ((ok, bucket), (ok), (bucket), ())
            """)
        # 12: arg_max / arg_min / list() above UNNEST (full sorted comparison)
        if kind == 12:
            if C([True, False]):
                return ("full", f"""
                    SELECT t.id, {outer_expr} AS ok, u.j % 19 AS b,
                           arg_max(coalesce(t.s, 'nil') || '#' || cast(u.j as varchar), u.j) AS top_lbl,
                           arg_min(coalesce(t.s, 'nil') || '#' || cast(u.j as varchar), u.j) AS bot_lbl,
                           count(*) AS c
                    FROM {T} t, unnest(range({base_len} + t.id % 3)) AS u(j)
                    GROUP BY 1, 2, 3
                """)
            # list() above UNNEST (bounded list size via filter so full sorted comparison checks every element in order)
            src = C(["xs", "ss", "split"])
            if src == "xs":
                return ("full", f"""
                    SELECT t.id, {outer_expr} AS ok,
                           list(u.v ORDER BY u.pos) AS vals
                    FROM {T} t, unnest(t.xs) WITH ORDINALITY AS u(v, pos)
                    WHERE u.pos <= 25 OR u.pos % 500 = 0
                    GROUP BY 1, 2
                """)
            elif src == "ss":
                return ("full", f"""
                    SELECT t.id, {outer_expr} AS ok,
                           list(u.v ORDER BY u.pos) AS vals
                    FROM {T} t, unnest(t.ss) WITH ORDINALITY AS u(v, pos)
                    WHERE u.pos <= 20 OR u.pos % 400 = 0
                    GROUP BY 1, 2
                """)
            return ("full", f"""
                SELECT t.id, {outer_expr} AS ok,
                       list(u.v ORDER BY u.pos) AS vals
                FROM {T} t, unnest(string_split(t.csv, ',')) WITH ORDINALITY AS u(v, pos)
                WHERE u.pos <= 20 OR u.pos % 400 = 0
                GROUP BY 1, 2
            """)
        # 13: Variable-length range COPY order check against source (DuckDB reorders unnest(range(n + t.id % 3)))
        out_pq = f"{d}/copy_var_{idx}.parquet"
        return ("copy_var", (out_pq, outer_expr, f"""
            COPY (
                SELECT t.id, {outer_expr} AS ok, u.j, coalesce(t.s, 'nil') || ':' || cast(u.j as varchar) AS full_t
                FROM {T} t, unnest(range({base_len} + t.id % 3)) AS u(j)
            ) TO '{out_pq}' (FORMAT PARQUET)
        """))

    ok = bad = spilled = mid_batch = 0
    for i in range(N):
        mem = C([1, 2, 4, 4, 300, 0])
        workers = C([1, 2, 4, 8, 16])
        kind, payload = gen(i)
        flags = ["--workers", str(workers)]
        if mem > 0:
            flags = ["--memory", str(mem)] + flags
        if kind in ("copy_const", "copy_var"):
            out_pq, ok_expr, q = payload
            r = run_ib(flags, q)
            if r.returncode != 0:
                bad += 1
                print("BAD copy", q, r.stderr[-500:], flush=True)
                continue
            # Check exact row count, EVERY row's values, and strict source order directly (not via DuckDB's unnest order).
            src_rows = c.execute(f"SELECT id, {ok_expr} AS ok, coalesce(s, 'nil') AS s0 FROM {T} t ORDER BY id").fetchall()
            got_rows = c.execute(f"SELECT id, ok, j, full_t FROM '{out_pq}'").fetchall()
            os.remove(out_pq)
            expected = []
            for sid, sok, s0 in src_rows:
                n_el = base_len + (sid % 3) if kind == "copy_var" else base_len
                for j in range(n_el):
                    expected.append((sid, sok, j, f"{s0}:{j}"))
            if len(got_rows) != len(expected) or any(got_rows[k] != expected[k] for k in range(len(expected))):
                bad += 1
                mismatch = next(((k, got_rows[k], expected[k]) for k in range(min(len(got_rows), len(expected))) if got_rows[k] != expected[k]), None)
                print(f"BAD {kind} order/data len {len(got_rows)} vs {len(expected)} first={mismatch}", flush=True)
            else:
                ok += 1
            continue

        q = payload
        want = [[norm(v) for v in x] for x in c.execute(q).fetchall()]
        if kind != "top":
            want.sort()
        r = run_ib(flags, q)
        got = read_csv_rows(r.stdout)
        if kind != "top":
            got.sort()
        if r.returncode != 0 or got != want:
            bad += 1
            diff = next(((k, got[k], want[k]) for k in range(min(len(got), len(want))) if got[k] != want[k]), None)
            print(f"BAD #{i} kind={kind} mem={mem} w={workers} len={len(got)}/{len(want)}", q.strip(), r.stderr[-500:], "diff=", diff, flush=True)
            continue
        ok += 1
        # Check spill telemetry on single-batch UNNEST queries with small memory limit.
        if mem in (1, 2, 4):
            ex = run_ib(flags, "EXPLAIN ANALYZE " + q)
            w_bytes, p_bytes = parse_spill(ex.stdout)
            if w_bytes > 0:
                spilled += 1
                if p_bytes > 0 and w_bytes > p_bytes:
                    mid_batch += 1

    # Two lists of one table unnested side by side in SELECT, one unused, with and without a join below, at --memory 2, 8, 32, and unbounded.
    side_by_side = [
        ("unused_xs_plain", f"SELECT t.v2, count(*) FROM (SELECT t.*, unnest(t.xs) v, unnest(t.ss) v2 FROM {PAIR} t) t GROUP BY t.v2"),
        ("unused_xs_join",  f"SELECT t.v2, count(*) FROM (SELECT t.*, unnest(t.xs) v, unnest(t.ss) v2 FROM (SELECT a.* FROM {PAIR} a JOIN {PAIR} b ON a.id = b.id WHERE b.g < 6) t) t GROUP BY t.v2"),
        ("unused_ss_plain", f"SELECT t.v, count(*) FROM (SELECT t.*, unnest(t.xs) v, unnest(t.ss) v2 FROM {PAIR} t) t GROUP BY t.v"),
        ("unused_ss_join",  f"SELECT t.v, count(*) FROM (SELECT t.*, unnest(t.xs) v, unnest(t.ss) v2 FROM (SELECT a.* FROM {PAIR} a JOIN {PAIR} b ON a.id = b.id WHERE b.g < 6) t) t GROUP BY t.v"),
        ("unused_ss_rows",  f"SELECT t.id, t.v FROM (SELECT t.*, unnest(t.xs) v, unnest(t.ss) v2 FROM {PAIR} t) t WHERE t.id < 40"),
    ]
    for label, q in side_by_side:
        want = sorted([[norm(v) for v in x] for x in c.execute(q).fetchall()])
        for mem in (2, 8, 32, 0):
            w = C([2, 4])
            flags = ["--workers", str(w)] if mem == 0 else ["--memory", str(mem), "--workers", str(w)]
            r = run_ib(flags, q)
            got = sorted(read_csv_rows(r.stdout))
            if r.returncode != 0 or got != want:
                bad += 1
                diff = next(((k, got[k], want[k]) for k in range(min(len(got), len(want))) if got[k] != want[k]), None)
                print(f"BAD side_by_side={label} mem={mem} w={w} len={len(got)}/{len(want)}", r.stderr[-500:], "diff=", diff, flush=True)
            else:
                ok += 1

    # Row error inside a long UNNEST (failed cast mid-list) must fail cleanly.
    err_q = f"SELECT count(*) FROM {T} t, unnest(range({base_len})) u(j) WHERE cast(CASE WHEN u.j = {base_len - 1} THEN 'bad' ELSE '1' END AS INT) = 1"
    r = run_ib(["--memory", "1", "--workers", "4"], err_q)
    if r.returncode == 0:
        bad += 1
        print("BAD expected cast error in long UNNEST", flush=True)
    else:
        ok += 1

print(f"{seed} ok {ok} bad {bad} spilled {spilled} mid_batch {mid_batch}")
sys.exit(bool(bad))
