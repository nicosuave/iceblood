"""empty_unions.py BIN SEED N: random multi-branch UNION ALL queries and recursive steps with empty/non-empty
materialized CTEs, INNER/LEFT/FULL/SEMI/ANTI joins, runtime-emptied filters, scalar and grouped aggregates,
window functions, NULL columns, texts, and wide projections. Against DuckDB."""
import csv, io, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)


def make_cte(name, empty=False):
    if empty:
        return f"{name}(k, v, tag, w) as materialized (select 0::bigint, 0::bigint, 'a'::varchar, 0::bigint where false)"
    n = R.randint(1, 8)
    rows = []
    for i in range(n):
        k = "null::bigint" if R.random() < 0.15 else f"{R.randint(0, 6)}::bigint"
        v = "null::bigint" if R.random() < 0.2 else f"{R.randint(0, 10)}::bigint"
        tag = "null::varchar" if R.random() < 0.25 else f"'t{R.randint(0, 4)}'::varchar"
        w = f"{i}::bigint"
        rows.append(f"({k}, {v}, {tag}, {w})")
    return f"{name}(k, v, tag, w) as materialized (values {', '.join(rows)})"


def branch(names):
    x, y = R.choice(names), R.choice(names)
    kind = R.choice([
        "empty_lit", "plain", "filt_empty", "inner", "left", "full", "semi", "anti", "nulls",
    ])
    if kind == "empty_lit":
        return "select 0::bigint k, 0::bigint v, 'z'::varchar tag, 0::bigint w where false"
    if kind == "nulls":
        return "select null::bigint k, null::bigint v, null::varchar tag, 1::bigint w"
    if kind == "plain":
        return f"select k, v, tag, w from {x}"
    if kind == "filt_empty":
        return f"select k, v, tag, w from {x} where w > 100"
    if kind == "inner":
        return f"select a.k, coalesce(a.v, b.v) v, coalesce(a.tag, b.tag) tag, a.w from {x} a join {y} b on a.k = b.k"
    if kind == "left":
        return f"select a.k, b.v, coalesce(b.tag, a.tag) tag, a.w from {x} a left join {y} b on a.k = b.k"
    if kind == "full":
        return f"select coalesce(a.k, b.k) k, coalesce(a.v, b.v) v, coalesce(a.tag, b.tag) tag, coalesce(a.w, b.w) w from {x} a full join {y} b on a.k = b.k"
    if kind == "semi":
        return f"select a.k, a.v, a.tag, a.w from {x} a where exists (select 1 from {y} b where b.k = a.k)"
    return f"select a.k, a.v, a.tag, a.w from {x} a where not exists (select 1 from {y} b where b.k = a.k)"


def gen():
    if R.random() < 0.35:
        # Recursive multi-branch UNION ALL where some branches are empty on most turns.
        ctes = [make_cte("a", empty=R.random() < 0.3), make_cte("b", empty=R.random() < 0.5)]
        n_branches = R.randint(3, 6)
        b_sql = []
        for i in range(n_branches):
            if R.random() < 0.3:
                b_sql.append(f"select r.step + 1, r.k, r.v, r.tag from r join b on b.k = r.k where r.step < 4 and r.k % {n_branches} = {i}")
            elif R.random() < 0.4:
                b_sql.append(f"select r.step + 1, (coalesce(r.k, 0) + 1) % 6, coalesce(a.v, r.v), coalesce(a.tag, r.tag) from r left join a on a.k = r.k where r.step < 4 and r.k % {n_branches} = {i}")
            else:
                b_sql.append(f"select r.step + 1, (coalesce(r.k, 0) + 1) % 6, r.v + 1, r.tag from r where r.step < 4 and r.k % {n_branches} = {i}")
        base = "select 0::bigint step, 0::bigint k, 0::bigint v, 's'::varchar tag where false" if R.random() < 0.15 else "select 0::bigint step, i::bigint k, i::bigint v, 's' || i tag from range(3) t(i)"
        return (
            f"with recursive {', '.join(ctes)}, "
            f"r(step, k, v, tag) as ({base} union all select * from ({' union all '.join(b_sql)}) u) "
            f"select step, k, v, tag from r order by step nulls first, k nulls first, v nulls first, tag nulls first limit 300"
        )

    # Non-recursive multi-branch UNION ALL with empty/non-empty CTEs.
    ctes = [
        make_cte("e0", empty=True),
        make_cte("e1", empty=R.random() < 0.7),
        make_cte("t0", empty=R.random() < 0.25),
        make_cte("t1", empty=R.random() < 0.4),
    ]
    names = ["e0", "e1", "t0", "t1"]
    n_branches = R.randint(2, 7)
    union_sql = " union all ".join(branch(names) for _ in range(n_branches))
    wrap = R.choice(["plain", "plain", "scalar_agg", "group_agg", "window"])
    if wrap == "scalar_agg":
        outer = f"select count(*), sum(v), min(tag), max(w) from ({union_sql}) u"
    elif wrap == "group_agg":
        outer = f"select k, count(*), sum(v), min(tag) from ({union_sql}) u group by k order by k nulls first"
    elif wrap == "window":
        outer = f"select k, v, tag, row_number() over (partition by k order by v nulls first, w nulls first, tag nulls first) rn from ({union_sql}) u order by k nulls first, v nulls first, w nulls first, tag nulls first, rn limit 100"
    else:
        outer = f"select k, v, tag, w from ({union_sql}) u order by k nulls first, v nulls first, tag nulls first, w nulls first limit 200"
    return f"with {', '.join(ctes)} {outer}"


def theirs(q):
    try:
        return [["NULL" if v is None else str(v) for v in r] for r in duckdb.connect().execute(q).fetchall()]
    except duckdb.Error as e:
        return "error: " + str(e)[:200]


def ours(q):
    p = subprocess.run([BIN, "--no-init", q], capture_output=True, text=True, timeout=60)
    if p.returncode:
        return "error: " + p.stderr[:300]
    return [[v or "NULL" for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:]]


queries = [gen() for _ in range(N)]
bad = 0
with ThreadPoolExecutor(4) as pool:
    want = [theirs(q) for q in queries]
    for q, w, g in zip(queries, want, pool.map(ours, queries)):
        if g != w:
            bad += 1
            if bad <= 5:
                print(f"DIFF:\n  SQL:  {q}\n  WANT: {w[:5]}\n  GOT:  {g[:5]}")
print(f"{N} queries (seed {SEED}): {bad} different")
sys.exit(1 if bad else 0)
