"""distinct_recursion.py BIN SEED N: random recursive queries exercising SELECT DISTINCT in UNION ALL
and UNION steps, multi-table additive joins over settled tables, multi-branch UNION ALL steps with
settled guards, 1-row filters, and pre-turn cached lookup tables. Compares against DuckDB."""
import csv, io, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)


def gen_distinct_step():
    """UNION ALL or UNION recursion with SELECT DISTINCT, additive 3-table joins, duplicates, nulls, floats, texts."""
    union_kw = R.choice(["union all", "union all", "union"])
    distinct_kw = R.choice(["distinct", "distinct", ""])
    max_step = R.randint(3, 10)
    grid_n = R.randint(8, 30)
    dx_vals = [R.choice([-2, -1, 0, 1, 2]) for _ in range(R.randint(2, 5))]
    dx_sql = ", ".join(f"({v}::bigint)" for v in dx_vals)
    base_dups = R.random() < 0.5
    base_x = R.randint(0, grid_n // 2)
    base = f"select 0::bigint as s, {base_x}::bigint as x, 'a'::varchar as tag, -0.0::double as f, null::bigint as nb"
    if base_dups:
        base = f"{base} union all {base}"
    # Optional outer bijective rename or non-bijective projection over DISTINCT
    wrap = R.choice(["plain", "rename", "non_bij"])
    tag_expr = R.choice(["r.tag", "case when d.dx > 0 then r.tag || 'p' else r.tag end", "case when g.gx % 3 = 0 then null else 't' || (g.gx % 4)::varchar end"])
    f_expr = R.choice(["case when d.dx % 2 = 0 then -0.0::double else 0.0::double end", "(g.gx % 5)::double"])
    nb_expr = R.choice(["case when g.gx % 2 = 0 then null else g.gx end", "r.nb"])
    extra_pred = R.choice([
        "true",
        "g.gx <> r.x",
        "g.gx >= 0 and g.gx < l.lim",
        "(g.gx <> r.x or d.dx = 0)",
    ])
    core = (
        f"select {distinct_kw} r.s + 1 as s, g.gx as x, {tag_expr} as tag, {f_expr} as f, {nb_expr} as nb "
        f"from r, dirs d, grid g, lim l "
        f"where r.x + d.dx = g.gx and r.s < {max_step} and {extra_pred}"
    )
    if wrap == "rename":
        step = f"select t.s, t.x, t.tag, t.f, t.nb from ({core}) t"
    elif wrap == "non_bij":
        step = f"select t.s, t.x % 5 as x, t.tag, t.f, t.nb from ({core}) t"
    else:
        step = core
    limit_sql = f" limit {R.randint(5, 25)}" if R.random() < 0.2 else ""
    if limit_sql:
        outer = f"select count(*) from (select * from r{limit_sql}) q"
    else:
        outer = "select s, x, coalesce(tag, '<N>'), coalesce(f::varchar, '<N>'), coalesce(nb::varchar, '<N>') from r order by 1, 2, 3, 4, 5"
    return (
        f"with recursive "
        f"dirs(dx) as (values {dx_sql}), "
        f"grid(gx) as (select i::bigint from range({grid_n}) t(i)), "
        f"lim(lim) as (select {R.randint(grid_n // 2, grid_n)}::bigint), "
        f"r(s, x, tag, f, nb) as ({base} {union_kw} {step}) "
        f"{outer}"
    )


def gen_guarded_union():
    """Nested recursion with multi-branch UNION ALL guarded by settled 1-row filters and cached pre-turn lookup."""
    turns = R.randint(4, 14)
    n_branches = R.randint(2, 6)
    n_modes = R.randint(2, 4)
    inner_union = R.choice(["union", "union all"])
    moves_n = turns + 5
    branches = []
    for b in range(n_branches):
        mode = b % n_modes
        delta = R.choice([1, 2, 3])
        cap = R.randint(3, 8)
        cond = f"mv.d = {mode}"
        if R.random() < 0.3:
            cond += f" and mv.d >= 0"
        if R.random() < 0.25:
            # Guard that always fails for a subset of modes
            cond = f"mv.d = {n_modes + 5}"
        branches.append(
            f"select c.v + {delta} as v from chain c, mv where {cond} and c.v < mv.base_v + {cap}"
        )
    inner_step = " union all ".join(branches)
    use_exists = R.random() < 0.5
    exists_expr = "case when exists (select 1 from stops st join chain c on st.x = c.v) then 0 else 1 end" if use_exists else "1"
    return (
        f"with recursive "
        f"moves(s, d) as (select i::bigint, ((i * 7 + {R.randint(0, 5)}) % {n_modes})::bigint from range(1, {moves_n}) t(i)), "
        f"stops(x) as (select (i * 5)::bigint from range(1, 20) t(i)), "
        f"sim(r, v) as ("
        f"  select 0::bigint, 1::bigint "
        f"  union all ("
        f"    with recursive "
        f"      cur as (select * from sim), "
        f"      mv as (select cur.v as base_v, m.d from cur join moves m on cur.r + 1 = m.s limit 1), "
        f"      chain(v) as ("
        f"        select cur.v from cur "
        f"        {inner_union} "
        f"        select v from ({inner_step}) u"
        f"      ) "
        f"    select cur.r + 1, coalesce((select max(v) from chain), cur.v) + {exists_expr} "
        f"    from cur, mv where cur.r < {turns}"
        f"  )"
        f") select r, v from sim order by 1, 2"
    )


def gen_one_row_filter():
    """1-row materialized CTE with filter + compute, nulls, and short-circuiting."""
    a = R.choice(["0", "1", "2", "-3", "null::bigint"])
    b = R.choice(["0", "1", "2", "null::bigint"])
    pred = R.choice([
        "a = 1 and b = 0",
        "a <> 0 or b = 1",
        "a is null or b = 2",
        "a + b = 2",
        "a = 99",
    ])
    proj = R.choice([
        "a + 10, b * 2",
        "case when a = 0 then 0 else 100 // a end, b",
        "coalesce(a, -1), coalesce(b, -2)",
    ])
    if R.random() < 0.35:
        # False guard protecting a division by zero in compute
        pred = "a = 999"
        proj = "1 // coalesce(a, 0), b"
    return f"with one as materialized (select {a} as a, {b} as b) select {proj} from one where {pred}"


def gen():
    k = R.random()
    if k < 0.45:
        return gen_distinct_step()
    if k < 0.85:
        return gen_guarded_union()
    return gen_one_row_filter()


def theirs(q):
    try:
        rows = duckdb.connect().execute(q).fetchall()
        out = []
        for r in rows:
            row = []
            for v in r:
                if v is None:
                    row.append("NULL")
                elif isinstance(v, float) and v == 0.0:
                    row.append("0.0")
                else:
                    s = str(v)
                    row.append("0.0" if s == "-0.0" else s)
            out.append(row)
        return out
    except duckdb.Error as e:
        return "error: " + str(e)[:200]


def ours(q):
    p = subprocess.run([BIN, "--no-init", "--safe-mode", q], capture_output=True, text=True, timeout=60)
    if p.returncode:
        return "error: " + p.stderr[:300]
    rows = list(csv.reader(io.StringIO(p.stdout)))[1:]
    out = []
    for r in rows:
        out.append(["0.0" if v == "-0.0" else (v if v != "" else "NULL") for v in r])
    return out


queries = [gen() for _ in range(N)]
bad = 0
with ThreadPoolExecutor(4) as pool:
    want = [theirs(q) for q in queries]
    for idx, (q, w, g) in enumerate(zip(queries, want, pool.map(ours, queries))):
        if isinstance(w, list) and isinstance(g, list):
            w_cmp, g_cmp = sorted(w), sorted(g)
        else:
            w_cmp, g_cmp = w, g
        if w_cmp != g_cmp:
            bad += 1
            if bad <= 10:
                print(f"BAD #{idx}:\n  SQL: {q}\n  WANT: {w_cmp[:5]}\n  GOT:  {g_cmp[:5]}")
print(f"{N - bad}/{N} ok, {bad} bad")
sys.exit(1 if bad else 0)
