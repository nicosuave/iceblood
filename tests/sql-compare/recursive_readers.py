"""recursive_readers.py BIN SEED N: random recursive CTEs (UNION ALL, UNION, recurring) whose outer readers filter on
CTE columns (including dropped columns, risky guarded predicates, scalar subqueries, and LIMIT on endless recursions),
read few or zero columns, and sometimes add a second outer reader. Compared against DuckDB."""
import csv, io, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)


def make_filter(has_param, allow_risky):
    parts = []
    choices = [
        f"i = {R.randint(0, 12)}",
        f"i >= {R.randint(1, 8)}",
        f"i % {R.choice([2, 3, 5])} = 0",
        f"x % {R.choice([2, 3, 7])} = {R.randint(0, 1)}",
        f"length(s) >= {R.randint(2, 10)}",
        "s is not null",
        "(i % 2 = 0 or x % 3 = 0)",
        f"d > {R.choice([0, 2, 5])}",
    ]
    for _ in range(R.randint(1, 2)):
        parts.append(R.choice(choices))
    if allow_risky and R.random() < 0.25:
        guard = "i > (select 0)" if has_param else "i <> 0"
        parts.append(f"{guard} and 100 // i > {R.randint(5, 40)}")
    elif has_param:
        parts.append(f"i > (select {R.randint(0, 4)})")
    if R.random() < 0.15:
        parts.append("random() >= 0.0")
    return " and ".join(parts)


def make_select(cols_mode):
    if cols_mode == "none":
        return "select count(*) c from r"
    if cols_mode == "one":
        col = R.choice(["i", "x", "s", "d", "length(s) l"])
        return f"select {col} from r"
    if cols_mode == "two":
        a, b = R.sample(["i", "x", "s", "d"], 2)
        return f"select {a}, {b} from r"
    return "select i, x, s, d from r"


def gen():
    kind = R.randrange(13)
    # 0-4: UNION ALL simple repeatable step; 5-6: UNION ALL general step (NOT EXISTS / list);
    # 7-8: UNION; 9: endless UNION ALL with LIMIT;
    # 10-11: many-turn batched filter (> BATCH rows, text compaction, dropped columns);
    # 12: fanout crossing BATCH threshold (small turns -> large turn >= 2048).
    if kind in (10, 11):
        seed_rows = R.choice([1, 2, 4])
        turns = R.choice([500, 1200, 2047, 2048, 2500]) if seed_rows == 1 else R.choice([400, 600, 1000])
        grow_text = kind == 11
        base_s = f"repeat('a', {R.choice([16, 128, 512])})" if grow_text else "'s' || q.k::varchar"
        step_s = (
            f"left('k' || (i + 1)::varchar || '_' || coalesce(s, 'z'), {R.choice([64, 256, 768])})"
            if grow_text
            else "case when i % 7 = 0 then null else 't' || ((i + x) % 19)::varchar end"
        )
        filt = R.choice([
            f"i = {turns}",
            f"i % {R.choice([3, 7, 11, 50])} = 0",
            f"i >= {turns - 5}",
            f"i in (0, {turns // 2}, {turns})",
            "i > 0 and x % 5 = 0",
        ])
        if R.random() < 0.25:
            filt = f"({filt}) and s is not null"
        agg = R.choice([
            "select count(*), coalesce(sum(i), 0), coalesce(sum(length(s)), 0) from r",
            "select count(*), coalesce(min(s), 'N'), coalesce(max(s), 'N') from r",
            "select count(*) from r",
        ])
        return (
            f"with recursive r(i, x, s) as ("
            f"select 0::bigint, q.k::bigint, {base_s} from range({seed_rows}) q(k) "
            f"union all "
            f"select i + 1, (x * 7 + i + 3) % 997, {step_s} from r where i < {turns}"
            f") {agg} where {filt}"
        )
    if kind == 12:
        depth = R.choice([11, 12])
        keep_steps = sorted(R.sample(range(depth + 1), R.randint(2, 4)))
        in_list = ", ".join(str(s) for s in keep_steps)
        return (
            f"with recursive r(step, k, tag) as ("
            f"select 0::bigint, 0::bigint, 't0'::varchar "
            f"union all "
            f"select step + 1, k * 2 + b, 't' || ((k + b) % 17)::varchar "
            f"from r, (values (0::bigint), (1::bigint)) t(b) where step < {depth}"
            f") select count(*), coalesce(sum(k), 0), coalesce(min(tag), 'N') from r where step in ({in_list})"
        )
    if kind == 9:
        has_param = R.random() < 0.4
        filt = R.choice([
            f"i % {R.choice([2, 3, 4, 5])} = 0",
            f"i >= {R.randint(2, 8)} and i % 2 = 0",
            f"i % 2 = 0 and i > (select {R.randint(1, 5)})" if has_param else f"i > {R.randint(1, 5)}",
            "i <> 0 and 100 // i > 0" if not has_param else "i > (select 0) and 100 // i > 0",
        ])
        lim = R.choice([0, 1, 3, 7, 15])
        cols = R.choice(["i", "x", "s", "i, s"])
        return (
            f"with recursive r(i, x, s, d) as ("
            f"select 0::bigint, 1::bigint, 'a'::varchar, 1.50::decimal(18,2) "
            f"union all "
            f"select i + 1, (x * 3 + 1) % 97, left(s || 'x', 20), (d + 0.25)::decimal(18,2) from r"
            f") select {cols} from r where {filt} limit {lim}"
        )

    is_union = kind in (7, 8)
    general = kind in (5, 6)
    second_reader = R.random() < 0.25
    turns = R.randint(4, 14)
    seed_rows = R.choice([1, 2, 5])
    if is_union:
        mod = R.choice([7, 13, 19])
        base = f"select (q.k % {mod})::bigint, (q.k * 2)::bigint, 't' || (q.k % 5), (q.k + 0.5)::decimal(18,2) from range({seed_rows}) q(k)"
        step_where = f"where i < {turns}" if R.random() < 0.5 else ""
        step = (
            f"select (i + 1) % {mod}, (x + 3) % {mod}, "
            f"case when i % 4 = 0 then null else left(coalesce(s, 'z') || 'a', 12) end, "
            f"((d + 0.5) % 9)::decimal(18,2) from r {step_where}"
        )
        op = "union"
    else:
        base = f"select 0::bigint, q.k::bigint, 's' || q.k, (q.k + 1.25)::decimal(18,2) from range({seed_rows}) q(k)"
        extra = ""
        if general:
            extra = R.choice([
                " and not exists (select 1 from (values (999), (1000)) t(v) where t.v = x + i)",
                " and exists (select 1 from (values (0), (1)) t(v) where t.v = (i + x) % 2)",
            ])
        step = (
            f"select i + 1, (x * 5 + i) % 53, "
            f"case when i % 5 = 0 then null else left(coalesce(s, 'b') || 'x', 24) end, "
            f"(d + 0.75)::decimal(18,2) from r where i < {turns}{extra}"
        )
        op = "union all"

    if second_reader:
        f1 = make_filter(R.random() < 0.2, not is_union)
        unfiltered2 = R.random() < 0.35
        f2 = "" if unfiltered2 else " where " + make_filter(R.random() < 0.2, not is_union)
        q1 = f"select i::varchar a, coalesce(s, 'N') b from r where {f1}"
        q2 = R.choice([
            f"select x::varchar a, d::varchar b from r{f2}",
            f"select count(*)::varchar a, 'cnt' b from r{f2}",
            f"select i::varchar a, coalesce(s, 'N') b from r{f2}",
        ])
        return f"with recursive r(i, x, s, d) as ({base} {op} {step}) select a, b from ({q1} union all {q2}) t order by all"

    cols_mode = R.choice(["none", "one", "one", "two", "all"])
    has_param = R.random() < 0.25
    filt = make_filter(has_param, True)
    sel = make_select(cols_mode)
    order = "" if cols_mode == "none" else " order by all"
    return f"with recursive r(i, x, s, d) as ({base} {op} {step}) {sel} where {filt}{order}"


def norm(v):
    if v is None or v in ("NULL", ""):
        return "NULL"
    return str(v)


def theirs(q):
    try:
        rows = duckdb.connect().execute(q).fetchall()
        return [[norm(v) for v in row] for row in rows]
    except duckdb.Error as e:
        return "error: " + str(e)[:200]


def ours(item):
    q, mem = item
    cmd = [BIN, "--no-init", "--workers", str(1 + len(q) % 3)]
    if mem is not None:
        cmd += ["--memory", str(mem)]
    cmd.append(q)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if p.returncode:
        return "error: " + p.stderr[-200:]
    return [[norm(v) for v in row] for row in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (row and row[0].startswith("time_us"))]


items = [(gen(), R.choice([1, 2]) if i % 4 == 0 else None) for i in range(N)]
bad = refused = 0
with ThreadPoolExecutor(4) as pool:
    want = [theirs(q) for q, _ in items]
    got = list(pool.map(ours, items))
    for (q, mem), w, g in zip(items, want, got):
        if isinstance(w, str):
            refused += 1
            continue
        if g != w:
            bad += 1
            if bad <= 5:
                print("BAD", f"mem={mem}", q, "\n  duckdb  ", str(w)[:400], "\n  iceblood", str(g)[:400])
print(f"{N} queries, {refused} that DuckDB refuses, {bad} different")
sys.exit(bad > 0 or refused * 2 > N)
