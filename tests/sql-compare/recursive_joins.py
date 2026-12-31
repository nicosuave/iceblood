"""recursive_joins.py BIN SEED N: random recursive queries with invariant WITH CTEs (read by base, step-only, or unread),
LEFT, SEMI (EXISTS), ANTI (NOT EXISTS), and chained joins across UNION ALL and UNION, with NULLs, duplicate build keys,
text columns, residual ON predicates, and both Rerun and general-path steps. Against DuckDB."""
import csv, io, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)


def make_cte(name, max_k, with_dups, with_nulls, empty=False):
    if empty:
        return f"{name}(k, v, tag) as (select 0::bigint, 0::bigint, 'a'::varchar where false)"
    n = R.randint(3, 8 if with_dups else max_k + 1)
    rows = []
    counts = {}
    for i in range(n):
        if with_dups:
            k = R.randint(0, max_k)
            while counts.get(k, 0) >= 2:
                k = (k + 1) % (max_k + 1)
        else:
            k = i % (max_k + 1)
            while counts.get(k, 0) >= 1:
                k = (k + 1) % (max_k + 1)
        counts[k] = counts.get(k, 0) + 1
        if with_nulls and R.random() < 0.2:
            k_s = "null::bigint"
        else:
            k_s = f"{k}::bigint"
        v_s = "null::bigint" if (with_nulls and R.random() < 0.2) else f"{R.randint(0, 9)}::bigint"
        t_s = "null::varchar" if (with_nulls and R.random() < 0.25) else f"'t{R.randint(0, 5)}'::varchar"
        rows.append(f"({k_s}, {v_s}, {t_s})")
    return f"{name}(k, v, tag) as (values {', '.join(rows)})"


def gen():
    union = R.choice(["union all", "union"])
    max_k = R.randint(5, 9)
    empty_a = R.random() < 0.1
    empty_b = R.random() < 0.15
    ctes = [
        make_cte("a", max_k, R.random() < 0.6, R.random() < 0.5, empty=empty_a),
        make_cte("b", max_k, R.random() < 0.6, R.random() < 0.5, empty=empty_b),
        make_cte("c", max_k, True, R.random() < 0.4, empty=R.random() < 0.15),
    ]

    # Base: sometimes empty, sometimes reading CTE a, sometimes literal rows.
    empty_base = R.random() < 0.1
    if empty_base:
        base = "select 0::bigint step, 0::bigint k, 0::bigint v, 'b'::varchar tag where false"
    elif R.random() < 0.5:
        base = "select 0::bigint step, k, coalesce(v, 0)::bigint v, tag from a where k is not null and k < 4"
    else:
        n_base = R.randint(1, 4)
        vals = []
        for i in range(n_base):
            k_s = "null::bigint" if R.random() < 0.15 else f"{R.randint(0, max_k)}::bigint"
            t_s = "null::varchar" if R.random() < 0.2 else f"'s{i}'::varchar"
            vals.append(f"(0::bigint, {k_s}, {i}::bigint, {t_s})")
        base = f"select * from (values {', '.join(vals)}) t(step, k, v, tag)"

    max_step = R.randint(2, 4)
    # Choose step shape: LEFT, ANTI, SEMI, or chained combinations, plus optional GROUP BY to hit general path.
    use_group = R.random() < 0.25
    joins = []
    conds = [f"r.step < {max_step}"]
    nxt_k = f"(coalesce(r.k, 0) + 1) % {max_k + 1}"
    nxt_v = "coalesce(r.v, 0) + 1"
    nxt_tag = "r.tag"

    has_left = R.random() < 0.75
    has_semi = R.random() < 0.4
    has_anti = R.random() < 0.5
    if not (has_left or has_semi or has_anti):
        has_left = True
    if has_left:
        res = R.choice(["", " and a.v > r.v", " and a.tag is not null", " and (a.v is null or a.v % 2 = 0)"])
        joins.append(f"left join a on a.k = r.k{res}")
        nxt_k = R.choice([
            f"(coalesce(a.v, r.k, 0) + 1) % {max_k + 1}",
            f"(coalesce(r.k, 0) + 1) % {max_k + 1}",
            "case when a.k is null then null else (a.k + 1) % " + str(max_k + 1) + " end",
        ])
        nxt_v = R.choice(["coalesce(a.v, -1)", "coalesce(r.v, 0) + coalesce(a.v, 1)"])
        nxt_tag = R.choice(["a.tag", "coalesce(a.tag, r.tag)", "case when a.k is null then 'miss' else a.tag end"])
        if R.random() < 0.3:
            conds.append(R.choice(["a.k is null", "a.k is not null", "(a.v is null or a.v < 7)"]))
    if has_semi:
        res = R.choice(["", " and b.v is not null", " and b.v >= r.step"])
        conds.append(f"exists (select 1 from b where b.k = r.k{res})")
    if has_anti:
        res = R.choice(["", " and c.v > 2", " and c.tag = 't1'"])
        conds.append(f"not exists (select 1 from c where c.k = r.k{res})")

    from_clause = "from r " + " ".join(joins)
    where_clause = "where " + " and ".join(conds)
    if use_group:
        step = f"select r.step + 1, {nxt_k}, max({nxt_v})::bigint, min({nxt_tag}) {from_clause} {where_clause} group by r.step + 1, {nxt_k}"
    else:
        step = f"select r.step + 1, {nxt_k}, {nxt_v}, {nxt_tag} {from_clause} {where_clause}"

    return (
        f"with recursive {', '.join(ctes)}, "
        f"r(step, k, v, tag) as ({base} {union} {step}) "
        f"select step, k, v, tag from r order by step nulls first, k nulls first, v nulls first, tag nulls first limit 500"
    )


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
