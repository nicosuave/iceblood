"""recursive_steps.py BIN SEED N: random recursive queries whose steps are whole queries: `WITH` queries read several times, in laterals
over the row before or over all of them, the same `EXISTS`, `IN` and groupings in several places, sides told apart by a constant,
scalar subqueries, and lists, structs and maps that the step returns in another type than the base. Against DuckDB."""
import csv, io, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)

def pred(a):
    return R.choice([f"{a}.g%2=0", f"{a}.g>2", f"{a}.v%3=1", f"{a}.v>{a}.g", f"{a}.k=1", f"{a}.k=2", "true"])

def source(first):
    """Rows (k, g, v) that depend on the row before, `s`."""
    grid = R.choice([f"generate_series(1,{R.randint(2, 9)}) t(g)", f"range({R.randint(2, 9)}) t(g)", "(values (1),(2),(3),(5)) t(g)",
                     "(select unnest([1,2,4,7]) g) t", "d t"])
    v = R.choice(["(s.a+t.g)%11", "(s.a*t.g+s.i)%7", "s.l[(t.g%2)::int+1]", "s.a%5", "(t.g*3+s.i)%4"])
    k = R.choice(["1", "t.g%3", "(s.a+t.g)%2"])
    if R.random() < .3:
        return f"select 1 k, t.g, {v} v from {grid} union all select 2, t.g, ({v})+1 from {grid}"
    return f"select {k} k, t.g, {v} v from {grid}"

def later(names):
    """Rows (k, g, v) from those of the queries before."""
    x, y = R.choice(names), R.choice(names)
    return R.choice([
        f"select x.k, x.g, x.v from {x} x where {pred('x')}",
        f"select x.k, x.g, y.v from {x} x join {y} y on x.g=y.g and {pred('y')}",
        f"select x.k, x.g, x.v from {x} x left join {y} y on x.g=y.v and {pred('y')} where y.g is null",
        f"select min(x.k) k, x.g, sum(x.v)::bigint v from {x} x group by x.g having count(*)=1",
        f"select x.k, min(x.g) g, max(x.v) v from {x} x group by x.k, x.v%3",
        f"select x.k, x.g, x.v from {x} x union select y.k, y.g, y.v from {y} y where {pred('y')}",
        f"select x.k, x.g, x.v from {x} x where exists (select 1 from {y} y where y.g=x.v)",
        f"select x.k, x.g, x.v from {x} x where x.v not in (select y.g from {y} y where {pred('y')} group by y.g)",
        f"select x.k, x.g, (select max(y.v) from {y} y where y.k<=x.k) v from {x} x",
    ])

def value(names):
    x, y = R.choice(names), R.choice(names)
    same = f"select g from {y} group by g having count(*)>=1"
    return R.choice([
        f"(select coalesce(sum(v),0) from {x})", f"(select count(*) from {x} where {pred(x)})",
        f"(select count(*) from {x} where g in ({same}))", f"(select count(*) from {x} where v in ({same}))",
        f"(select coalesce(max(v),3) from {x} where k=1)", f"(select coalesce(max(v),4) from {x} where k=2)",
        f"exists (select 1 from {x} where v>5)::int", f"(select count(distinct v) from {x})",
        f"(exists (select g from {x} group by g having count(*)>1 union all select v from {y} group by v having count(*)>2))::int",
    ])

LISTS = [("[1,2]::int[]", ["[n.a, n.i]", "[n.a::bigint, 3]", "(select list(v order by v, g) from {x})[1:2] || [1,2]", "[1.5, n.a]"]),
         ("[1,2]::bigint[]", ["[n.a::int, 7::int]", "s.l || [n.a::int]"])]
NESTED = [("[]::int[][]", ["s.q || [[n.a]]", "s.q[2:]", "s.q || [s.l]"]), ("{'x':1}", ["{'x':n.a}", "{'x':'7'}"]), ("map{'x':1}", ["map{'x':n.a}", "s.q"])]

def gen():
    names, ctes = [], []
    for i in range(R.randint(2, 6)):
        q = source(i == 0) if not names or R.random() < .2 else later(names)
        names.append(f"c{i}")
        ctes.append(f"c{i}(k,g,v) as {R.choice(['', '', 'materialized ', 'not materialized '])}({q})")
    (l0, ls), (q0, qs) = R.choice(LISTS), R.choice(NESTED)
    l, q = R.choice(ls).replace("{x}", R.choice(names)), R.choice(qs)
    # A branch of the step for even rows, and another for odd ones.
    a = " + ".join(value(names) for _ in range(R.randint(1, 3)))
    b = " + ".join(value(names) for _ in range(R.randint(1, 2)))
    inner = f"with {', '.join(ctes)} "
    step = f"select ({a})%50 a, s.i i where s.a%2=0 union all select ({b})%50, s.i where s.a%2<>0" if R.random() < .5 else f"select ({a})%50 a, s.i i"
    l = l if "(select" not in l else "[n.a, 4]"
    turns, rows = R.randint(2, 5), R.choice([1, 1, 3])
    return (f"with recursive d(g) as (select i::bigint from range(1,6) r(i)), "
            f"s(i, a, l, q) as (select 0, i::bigint, {l0}, {q0} from range({rows}) r(i) union all "
            f"select s.i+1, n.a, {l}, {q} from s cross join lateral ({inner}{step}) n where s.i<{turns}) "
            f"select i, a, l::varchar l, q::varchar q from s order by all")

def theirs(q):
    try:
        return [["NULL" if v is None else str(v) for v in r] for r in duckdb.connect().execute(q).fetchall()]
    except duckdb.Error as e:
        return "error: " + str(e)[:200]

def ours(q, *more):
    p = subprocess.run([BIN, "--no-init", *more, q], capture_output=True, text=True, timeout=120)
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
