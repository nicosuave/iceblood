"""multi_table_eq_joins.py BIN SEED N: random non-recursive and recursive queries combining weak
two-table equalities (INT, SMALLINT, VARCHAR, NULLs) with multi-table additive equalities
(a.x + b.dx = c.x, a.x - b.dx = c.x, SMALLINT overflow-checked arithmetic, DECIMAL, DATE + INT),
small factor tables (0 to 16 rows), 1-row filter tables, and optional LEFT/SEMI/ANTI joins.
Compares against DuckDB."""
import csv, io, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)


def gen_non_recursive_grid():
    """3- or 4-table non-recursive join with weak key + small factor + 1-2 additive equalities."""
    w = R.randint(8, 25)
    h = R.randint(8, 25)
    key_kind = R.choice(["varchar", "int", "smallint", "nullable_varchar", "nullable_int"])
    card = R.randint(2, 8)
    n_dirs = R.choice([0, 1, 2, 4, 6, 9])
    if n_dirs == 0:
        dirs_sql = "select 1::smallint as dx, 0::smallint as dy where false"
    else:
        pairs = [(R.randint(-2, 2), R.randint(-2, 2)) for _ in range(n_dirs)]
        dirs_sql = "values " + ", ".join(f"({dx}::smallint, {dy}::smallint)" for dx, dy in pairs)
    if key_kind == "varchar":
        v_expr = f"chr((65 + ((x // 3 + y // 3) % {card}))::integer)"
    elif key_kind == "nullable_varchar":
        v_expr = f"case when (x + y) % 7 = 0 then null else chr((65 + ((x // 3 + y // 3) % {card}))::integer) end"
    elif key_kind == "int":
        v_expr = f"((x // 3 + y // 3) % {card})::integer"
    elif key_kind == "smallint":
        v_expr = f"((x // 3 + y // 3) % {card})::smallint"
    else:
        v_expr = f"case when (x * 3 + y) % 5 = 0 then null else ((x // 3 + y // 3) % {card})::integer end"

    sign_x = R.choice(["+", "-"])
    sign_y = R.choice(["+", "-"])
    use_two_dims = R.random() < 0.7
    use_extra_1row = R.random() < 0.4
    use_anti_or_left = R.choice(["none", "none", "semi", "anti", "left"])
    shift = R.choice([0, 0, 1, -1])
    shift_sql = f" + {shift}::smallint" if shift != 0 else ""

    eq_x = f"(f.x {sign_x} d.dx{shift_sql})::smallint = g.x" if R.random() < 0.5 else f"f.x::integer {sign_x} d.dx::integer = g.x::integer"
    preds = [eq_x, "f.v = g.v"]
    if use_two_dims:
        eq_y = f"(f.y {sign_y} d.dy)::smallint = g.y" if R.random() < 0.5 else f"f.y::integer {sign_y} d.dy::integer = g.y::integer"
        preds.append(eq_y)
    from_parts = ["grid f", "dirs d", "grid g"]
    ctes = [
        f"grid(x, y, v) as (select x::smallint, y::smallint, {v_expr} from generate_series(1, {w}) t1(x), generate_series(1, {h}) t2(y))",
        f"dirs(dx, dy) as ({dirs_sql})",
    ]
    if use_extra_1row:
        lim_val = R.randint(1, w)
        ctes.append(f"lim(mx) as (select {lim_val}::smallint)")
        from_parts.append("lim l")
        preds.append("f.x <= l.mx")

    extra_join = ""
    sel_extra = ""
    if use_anti_or_left != "none":
        ctes.append(f"banned(bx, by) as (select x::smallint, y::smallint from generate_series(1, {w}, 3) t1(x), generate_series(1, {h}, 4) t2(y))")
        if use_anti_or_left == "semi":
            preds.append("exists (select 1 from banned b where b.bx = g.x and b.by = g.y)")
        elif use_anti_or_left == "anti":
            preds.append("not exists (select 1 from banned b where b.bx = g.x and b.by = g.y)")
        else:
            extra_join = " left join banned b on b.bx = g.x and b.by = g.y"
            sel_extra = ", coalesce(sum(b.bx::bigint), 0)"

    where_sql = " and ".join(preds)
    from_sql = "(" + ", ".join(from_parts) + ")" if extra_join else ", ".join(from_parts)
    return (
        f"with {', '.join(ctes)} "
        f"select count(*), coalesce(sum(g.x::bigint * 31 + g.y::bigint), 0){sel_extra} "
        f"from {from_sql}{extra_join} where {where_sql}"
    )


def gen_non_recursive_types():
    """3-table additive joins over DECIMAL, DATE + INT, and BIGINT with weak 2-table key."""
    kind = R.choice(["decimal", "date", "bigint"])
    n = R.randint(15, 60)
    k = R.randint(2, 5)
    m = R.randint(1, 6)
    if kind == "decimal":
        offs = ", ".join(f"({R.randint(-2, 2)}.{R.choice(['00', '25', '50', '75'])}::decimal(8,2))" for _ in range(m))
        return (
            f"with t(x, c) as (select ((i * 25)::decimal(8,2) / 100)::decimal(8,2), (i % {k}) from range({n}) q(i)), "
            f"d(dx) as (values {offs}) "
            f"select count(*), coalesce(sum(b.x), 0::decimal(18,2)) from t a, d, t b "
            f"where a.x + d.dx = b.x and a.c = b.c"
        )
    if kind == "date":
        offs = ", ".join(f"({R.randint(-3, 3)}::integer)" for _ in range(m))
        return (
            f"with t(dt, c) as (select date '2024-01-01' + (i % 25)::integer, chr((65 + (i % {k}))::integer) from range({n}) q(i)), "
            f"d(dd) as (values {offs}) "
            f"select count(*), coalesce(min(b.dt)::varchar, '<N>') from t a, d, t b "
            f"where a.dt + d.dd = b.dt and a.c = b.c"
        )
    offs = ", ".join(f"({R.randint(-4, 4)}::bigint)" for _ in range(m))
    return (
        f"with t(x, y, c) as (select (i % 15)::bigint, (i // 15)::bigint, case when i % 9 = 0 then null else (i % {k}) end from range({n}) q(i)), "
        f"d(dx) as (values {offs}) "
        f"select count(*), coalesce(sum(b.x + b.y), 0) from t a, d, t b "
        f"where a.x + d.dx = b.x and a.c = b.c"
    )


def gen_recursive_flood():
    """Recursive UNION flood-fill / reachability with weak key + small factor + optional 1-row guard."""
    w = R.randint(6, 14)
    h = R.randint(6, 14)
    card = R.randint(2, 6)
    key_kind = R.choice(["varchar", "int", "nullable_varchar"])
    if key_kind == "varchar":
        v_expr = f"chr((65 + ((x // 3 + y // 3) % {card}))::integer)"
    elif key_kind == "nullable_varchar":
        v_expr = f"case when (x + y) % 8 = 0 then null else chr((65 + ((x // 3 + y // 3) % {card}))::integer) end"
    else:
        v_expr = f"((x // 3 + y // 3) % {card})::integer"

    use_all_seeds = R.random() < 0.5
    base_filter = "" if use_all_seeds else f" where x <= {R.randint(1, 3)} and y <= {R.randint(1, 3)}"
    n_dirs = R.choice([0, 2, 4])
    if n_dirs == 0:
        dirs_sql = "select 1::smallint as dx, 0::smallint as dy where false"
    elif n_dirs == 2:
        dirs_sql = "values (1::smallint, 0::smallint), (0::smallint, 1::smallint)"
    else:
        dirs_sql = "values (1::smallint, 0::smallint), (-1::smallint, 0::smallint), (0::smallint, 1::smallint), (0::smallint, -1::smallint)"

    use_lim = R.random() < 0.4
    ctes = [
        f"grid(x, y, v) as (select x::smallint, y::smallint, {v_expr} from generate_series(1, {w}) t1(x), generate_series(1, {h}) t2(y))",
        f"dirs(dx, dy) as ({dirs_sql})",
    ]
    from_list = ["flood f", "dirs d", "grid g"]
    preds = ["(f.x + d.dx)::smallint = g.x", "(f.y + d.dy)::smallint = g.y", "f.v = g.v"]
    if use_lim:
        ctes.append(f"lim(mx) as (select {R.randint(2, w)}::smallint)")
        from_list.append("lim l")
        preds.append("f.x <= l.mx")

    # Randomize FROM order so planner cannot rely on input order
    R.shuffle(from_list)
    ctes.append(
        f"flood(x, y, r, v) as ("
        f"select x, y, (x * 100 + y)::integer, v from grid{base_filter} "
        f"union "
        f"select g.x, g.y, f.r, f.v from {', '.join(from_list)} where {' and '.join(preds)})"
    )
    return (
        f"with recursive {', '.join(ctes)} "
        f"select count(*), coalesce(sum(r::bigint), 0) from (select x, y, min(r) as r from flood group by x, y)"
    )


def gen_recursive_distinct_4table():
    """4-table UNION ALL + SELECT DISTINCT recursive step with SMALLINT arithmetic, 1-row guard, and selective or weak lookup."""
    w = R.randint(6, 12)
    h = R.randint(6, 12)
    max_s = R.randint(0, 8)
    distinct_kw = R.choice(["distinct", "distinct", ""])
    union_kw = "union all" if distinct_kw else R.choice(["union", "union all"])
    with_weak = R.random() < 0.5
    empty_lim = R.random() < 0.15
    lim_sql = "select 0::smallint where false" if empty_lim else f"select {max_s}::smallint"

    card = R.randint(2, 4)
    from_list = ["walk w", "dirs d", "cells c", "lim l"]
    R.shuffle(from_list)
    preds = [
        "(w.x + d.dx)::smallint = c.x",
        "(w.y + d.dy)::smallint = c.y",
        "(c.x <> w.px or c.y <> w.py)",
        "w.s < l.n",
    ]
    if with_weak:
        preds.append("w.v = c.v")
    return (
        f"with recursive "
        f"cells(x, y, v) as (select x::smallint, y::smallint, chr((65 + ((x + y) % {card}))::integer) "
        f"from generate_series(1, {w}) t1(x), generate_series(1, {h}) t2(y) where (x * 7 + y * 3) % 5 <> 0), "
        f"dirs(dx, dy) as (values (1::smallint, 0::smallint), (-1::smallint, 0::smallint), (0::smallint, 1::smallint), (0::smallint, -1::smallint)), "
        f"lim(n) as ({lim_sql}), "
        f"walk(s, x, y, px, py, v) as ("
        f"select 0::smallint, x, y, (-1)::smallint, (-1)::smallint, v from cells where x = 1 and y = 1 "
        f"{union_kw} "
        f"select {distinct_kw} (w.s + 1)::smallint, c.x, c.y, w.x, w.y, c.v "
        f"from {', '.join(from_list)} where {' and '.join(preds)}) "
        f"select count(*), coalesce(max(s), -1), coalesce(sum(x::bigint * 17 + y::bigint), 0) from walk"
    )


def make_query():
    kind = R.choices(["grid", "types", "flood", "distinct4"], weights=[35, 15, 30, 20])[0]
    if kind == "grid":
        return gen_non_recursive_grid()
    if kind == "types":
        return gen_non_recursive_types()
    if kind == "flood":
        return gen_recursive_flood()
    return gen_recursive_distinct_4table()


def norm(val):
    if val is None:
        return ""
    return str(val)


def run_duck(q):
    con = duckdb.connect()
    try:
        rows = con.execute(q).fetchall()
        return ("ok", sorted(tuple(norm(c) for c in row) for row in rows))
    except Exception as e:
        return ("err", str(e))
    finally:
        con.close()


def run_ours(q):
    r = subprocess.run([BIN, "--no-init", "--workers", "4", q], capture_output=True, text=True)
    if r.returncode != 0:
        return ("err", r.stderr.strip()[:200])
    rows = list(csv.reader(io.StringIO(r.stdout)))
    if not rows:
        return ("ok", [])
    return ("ok", sorted(tuple(norm(c) for c in row) for row in rows[1:]))


def main():
    queries = [make_query() for _ in range(N)]
    bad = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        wants = list(pool.map(run_duck, queries))
        gots = list(pool.map(run_ours, queries))
    for i, (q, w, g) in enumerate(zip(queries, wants, gots)):
        if w[0] != g[0] or (w[0] == "ok" and w[1] != g[1]):
            bad += 1
            if bad <= 5:
                print(f"MISMATCH #{i} (seed {SEED}):\n  SQL: {q}\n  want={w}\n  got ={g}", file=sys.stderr)
    print(f"{N - bad}/{N} ok, {bad} bad")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
