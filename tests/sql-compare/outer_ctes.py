"""outer_ctes.py BIN SEED N: random laterals and correlated subqueries with chains of CTEs that read the outer row
and each other (including nested laterals, EXISTS, IN, scalar subqueries, ORDER BY .. LIMIT, MATERIALIZED / NOT
MATERIALIZED, aliases, `*`, and ordinality) over tables with duplicates and NULLs in the outer values, against DuckDB."""
import csv, io, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)

# Outer table with duplicate keys, NULL keys, negative values, and distinct ids for deterministic ordering.
OUTER = (
    "o(id, x, y, s) AS ("
    "VALUES (1, 1, 10, 'a'), (2, 1, 10, 'a'), (3, 1, NULL, 'a'), "
    "(4, NULL, 10, NULL), (5, NULL, NULL, NULL), (6, 2, 20, 'b'), "
    "(7, 2, 20, 'b'), (8, 0, -5, 'c'))"
)

def pred(a):
    return R.choice([
        f"{a}.k % 2 = 0",
        f"{a}.v > 2",
        f"{a}.k IS NULL",
        f"{a}.v IS NOT NULL",
        f"{a}.k IS DISTINCT FROM 1",
        "true",
    ])

def cte_base():
    grid = R.choice([
        f"range({R.randint(1, 5)}) t(g)",
        "(VALUES (0), (1), (2), (NULL)) t(g)",
        "unnest([1, 2, 3]) WITH ORDINALITY AS t(g, ord)",
    ])
    k_expr = R.choice([
        "o.x",
        "o.x + t.g",
        "coalesce(o.x, 0) + t.g",
        "CASE WHEN t.g % 2 = 0 THEN o.x ELSE o.y END",
        "o.y",
    ])
    v_expr = R.choice([
        "coalesce(o.y, 3) + coalesce(t.g, 0)",
        "coalesce(o.x, -1) * 3 + coalesce(t.g, 1)",
        "length(coalesce(o.s, '')) + coalesce(t.g, 0)",
        "o.x + o.y",
    ])
    if "ord" in grid:
        v_expr = f"({v_expr}) + t.ord"
    tail = R.choice(["", "", " ORDER BY 2 DESC NULLS LAST, 1 ASC NULLS FIRST LIMIT 2"])
    if R.random() < 0.25:
        return f"SELECT {k_expr} AS k, {v_expr} AS v FROM {grid} UNION ALL SELECT o.y, coalesce(o.x, 0) FROM range(2) r(i)"
    return f"SELECT {k_expr} AS k, {v_expr} AS v FROM {grid}{tail}"

def cte_next(names):
    x, y = R.choice(names), R.choice(names)
    kind = R.randrange(9)
    if kind == 0:
        return f"SELECT x.k, x.v FROM {x} x WHERE {pred('x')}"
    if kind == 1:
        return f"SELECT x.k, coalesce(x.v, 0) + coalesce(y.v, 0) AS v FROM {x} x JOIN {y} y ON x.k IS NOT DISTINCT FROM y.k AND {pred('y')}"
    if kind == 2:
        return f"SELECT x.k, coalesce(y.v, x.v) AS v FROM {x} x LEFT JOIN {y} y ON x.k = y.k WHERE {pred('x')}"
    if kind == 3:
        return f"SELECT x.k, sum(x.v)::bigint AS v FROM {x} x GROUP BY x.k HAVING count(*) >= 1"
    if kind == 4:
        return f"SELECT min(x.k) AS k, count(*)::bigint + coalesce(o.x, 0) AS v FROM {x} x"
    if kind == 5:
        return f"SELECT x.k, x.v FROM {x} x UNION SELECT y.k, y.v FROM {y} y WHERE {pred('y')}"
    if kind == 6:
        return f"SELECT x.k, x.v FROM {x} x WHERE EXISTS (SELECT 1 FROM {y} y WHERE y.k IS NOT DISTINCT FROM x.k)"
    if kind == 7:
        return f"SELECT x.k, x.v FROM {x} x WHERE x.k IN (SELECT y.k FROM {y} y WHERE {pred('y')})"
    return f"SELECT x.k, (SELECT max(y.v) FROM {y} y WHERE y.k IS NOT DISTINCT FROM x.k) AS v FROM {x} x ORDER BY 1 NULLS LAST, 2 NULLS LAST LIMIT 3"

def scalar_read(names):
    x, y = R.choice(names), R.choice(names)
    return R.choice([
        f"(SELECT coalesce(sum(v), 0) FROM {x})",
        f"(SELECT count(*) FROM {x} WHERE {pred(x)})",
        f"(SELECT count(*) FROM {x} a JOIN {y} b ON a.k IS NOT DISTINCT FROM b.k)",
        f"(SELECT first(v) FROM (SELECT v FROM {x} ORDER BY v DESC NULLS LAST, k ASC NULLS FIRST))",
        f"(EXISTS (SELECT 1 FROM {x} WHERE {pred(x)}))::int",
        f"(o.x IN (SELECT k FROM {x}))::int",
        f"(SELECT coalesce(sum(l2.w), 0) FROM (VALUES (1), (2), (NULL)) u(z) CROSS JOIN LATERAL (SELECT coalesce(a.v, 0) + coalesce(u.z, 0) AS w FROM {x} a WHERE a.k IS NOT DISTINCT FROM u.z OR u.z IS NULL) l2)",
    ])

def gen():
    names, ctes = [], []
    n_ctes = R.randint(2, 5)
    for i in range(n_ctes):
        body = cte_base() if i == 0 or R.random() < 0.2 else cte_next(names)
        name = f"c{i}"
        mat = R.choice(["", "", "MATERIALIZED ", "NOT MATERIALIZED "])
        ctes.append(f"{name}(k, v) AS {mat}({body})")
        names.append(name)
    # Sometimes add an unread CTE (with a safe runtime error like 1 // 0) to verify it does not execute.
    if R.random() < 0.2:
        ctes.append(f"unused_c(u) AS {R.choice(['', 'MATERIALIZED '])}(SELECT 1 // 0 + coalesce(o.x, 0))")
    inner_with = f"WITH {', '.join(ctes)} "
    shape = R.randrange(4)
    if shape == 0:
        # CROSS or LEFT JOIN LATERAL with multiple readers across joins and subqueries.
        jkind = R.choice(["CROSS JOIN LATERAL", "LEFT JOIN LATERAL"])
        on_clause = "" if jkind == "CROSS JOIN LATERAL" else " ON true"
        a, b = R.choice(names), R.choice(names)
        e1, e2 = scalar_read(names), scalar_read(names)
        lat = f"({inner_with}SELECT coalesce(sum(a.v), 0) + coalesce({e1}, 0) AS r1, coalesce(count(b.k), 0) + coalesce({e2}, 0) AS r2 FROM {a} a LEFT JOIN {b} b ON a.k IS NOT DISTINCT FROM b.k)"
        return f"WITH {OUTER} SELECT o.id, o.x, o.y, l.* FROM o {jkind} {lat} l{on_clause} ORDER BY o.id"
    if shape == 1:
        # Correlated scalar subquery containing WITH CTEs.
        e1, e2 = scalar_read(names), scalar_read(names)
        sub = f"({inner_with}SELECT coalesce({e1}, -1) * 7 + coalesce({e2}, -2))"
        return f"WITH {OUTER} SELECT o.id, {sub} AS res FROM o ORDER BY o.id"
    if shape == 2:
        # Correlated EXISTS / NOT EXISTS in WHERE containing WITH CTEs.
        a, b = R.choice(names), R.choice(names)
        neg = R.choice(["", "NOT "])
        sub = f"({inner_with}SELECT 1 FROM {a} a JOIN {b} b ON a.k IS NOT DISTINCT FROM b.k WHERE {pred('a')})"
        return f"WITH {OUTER} SELECT o.id, o.x, o.y FROM o WHERE {neg}EXISTS {sub} ORDER BY o.id"
    # Nested LATERAL with outer and inner correlated CTEs.
    a = R.choice(names)
    inner_lat = f"CROSS JOIN LATERAL (WITH d(w) AS (SELECT coalesce(a.v, 0) + coalesce(u.z, 0) FROM {a} a) SELECT coalesce(sum(d1.w + d2.w), 0) AS s FROM d d1, d d2) l2"
    lat = f"({inner_with}SELECT coalesce(sum(l2.s), 0) AS s, coalesce({scalar_read(names)}, 0) AS t FROM (VALUES (1), (NULL), (2)) u(z) {inner_lat})"
    return f"WITH {OUTER} SELECT o.id, l.s, l.t FROM o CROSS JOIN LATERAL {lat} l ORDER BY o.id"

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
bad = refused = 0
with ThreadPoolExecutor(4) as pool:
    want = [theirs(q) for q in queries]
    for q, w, g in zip(queries, want, pool.map(ours, queries)):
        if isinstance(w, str):
            refused += 1
            continue
        if g != w:
            bad += 1
            if bad <= 5:
                print("BAD", q, "\n  duckdb  ", str(w)[:400], "\n  iceblood", str(g)[:400])
print(f"{N} queries, {refused} that DuckDB refuses, {bad} different")
sys.exit(bad > 0 or refused * 2 > N)
