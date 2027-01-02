"""nested_recursion.py BIN SEED N: random recursive queries with INTEGER[], INTEGER[][], VARCHAR[],
STRUCT with a list, and MAP columns in base, step and result, across UNION, UNION ALL and USING KEY,
with 1 and 4 workers and --memory 100, against DuckDB."""
import csv, io, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)

def int_list_base():
    return R.choice([
        "[i::int, (i + 1)::int]",
        "[]::int[]",
        "case when i % 2 = 0 then [i::int] else null::int[] end",
        "(select list((i + g)::int order by g) from range(1, 4) t(g))",
    ])

def int_list_step(cyclic=False):
    opts = [
        "(select list(((s.i + g) % 9)::int order by g) from range(1, 4) t(g))",
        "case when s.i % 4 = 1 then []::int[] else [(s.k % 5)::int, (s.i % 5)::int] end",
        "case when s.i % 3 = 0 then null::int[] else [(s.i % 7)::int, ((s.i + s.k) % 7)::int] end",
    ]
    if not cyclic:
        opts.extend([
            "coalesce(s.il, []::int[])[1:3] || [((s.i + s.k) % 11)::int]",
            "case when s.i % 3 = 0 then null::int[] else (select list(v::int order by v) from (select unnest(coalesce(s.il, [0::int])) v union all select (s.i % 7)::int) q) end",
        ])
    return R.choice(opts)

def nested_list_base():
    return R.choice([
        "[[i::int], [(i + 1)::int, (i + 2)::int]]::int[][]",
        "[]::int[][]",
        "case when i = 0 then null::int[][] else [[i::int]]::int[][] end",
    ])

def nested_list_step(cyclic=False):
    opts = [
        "case when s.i % 3 = 0 then []::int[][] else [[(s.i % 4)::int], [(s.k % 4)::int, ((s.i + 1) % 4)::int]]::int[][] end",
        "case when s.i % 4 = 2 then null::int[][] else (select list([(s.i + g)::int, g::int] order by g) from range(2) t(g)) end",
    ]
    if not cyclic:
        opts.append("(coalesce(s.ll, []::int[][])[1:2]) || [[(s.i % 7)::int, (s.k % 5)::int]]::int[][]")
    return R.choice(opts)

def str_list_base():
    return R.choice([
        "['a' || i::varchar, 'b' || i::varchar]::varchar[]",
        "[]::varchar[]",
        "(select list('p' || (i + g)::varchar order by g) from range(3) t(g))",
        "case when i % 2 = 1 then null::varchar[] else ['init']::varchar[] end",
    ])

def str_list_step(cyclic=False):
    opts = [
        "(select list('t' || ((s.i + g) % 8)::varchar order by g) from range(3) t(g))",
        "case when s.i % 3 = 1 then null::varchar[] else (select list(w order by w) from (select 'k' || s.k::varchar w union all select 'i' || (s.i % 6)::varchar) q) end",
    ]
    if not cyclic:
        opts.append("coalesce(s.sl, []::varchar[])[1:2] || ['x' || ((s.i + s.k) % 9)::varchar]")
    return R.choice(opts)

def struct_base():
    return R.choice([
        "{'tag': 'b' || i::varchar, 'nums': [i::int, (i + 2)::int]}",
        "{'tag': null::varchar, 'nums': []::int[]}",
        "{'tag': 's' || i::varchar, 'nums': (select list((i + g)::int order by g) from range(2) t(g))}",
    ])

def struct_step(cyclic=False):
    opts = [
        "{'tag': 'r' || ((s.i + s.k) % 7)::varchar, 'nums': (select list(((s.i + g) % 6)::int order by g) from range(1, 4) t(g))}",
        "case when s.i % 4 = 0 then {'tag': null::varchar, 'nums': null::int[]} else {'tag': 'z' || (s.k % 4)::varchar, 'nums': [(s.i % 4)::int]} end",
    ]
    if not cyclic:
        opts.append("{'tag': coalesce(s.st.tag, 'n') || ((s.i % 3)::varchar), 'nums': coalesce(s.st.nums, []::int[])[1:2] || [(s.i % 5)::int]}")
    return R.choice(opts)

def map_base():
    return R.choice([
        "map{'k': i::int, 'v': (i + 1)::int}",
        "map([], [])::map(varchar, int)",
        "case when i % 2 = 0 then map{'a': i::int} else null::map(varchar, int) end",
    ])

def map_step():
    return R.choice([
        "map{'k': (s.k % 5)::int, 'i': (s.i % 9)::int}",
        "case when s.i % 3 = 2 then null::map(varchar, int) else map{'v': ((s.i + s.k) % 7)::int} end",
        "map((select list('m' || g::varchar order by g) from range(2) t(g)), (select list(((s.i + g) % 8)::int order by g) from range(2) t(g)))",
    ])

def gen(idx):
    mode = ["union_all", "union", "using_key_union", "using_key_all"][idx % 4]
    cyclic = (mode == "union" and (idx // 4) % 2 == 0)
    rows = R.choice([1, 2, 3])
    turns = R.randint(4, 14) if mode == "union_all" else R.randint(5, 16)
    il0, ll0, sl0, st0, mp0 = int_list_base(), nested_list_base(), str_list_base(), struct_base(), map_base()
    il1, ll1, sl1, st1, mp1 = int_list_step(cyclic), nested_list_step(cyclic), str_list_step(cyclic), struct_step(cyclic), map_step()
    with_outer = R.random() < 0.35
    outer_cte = "ref_tbl as materialized (select [10::int, 20::int] r_il, ['ref'::varchar] r_sl), " if with_outer else ""
    outer_tail = ", (select len(r_il) + len(r_sl) from ref_tbl) ref_n" if with_outer else ""

    if mode == "union_all":
        use_rec = R.random() < 0.3
        stop = f"s.i < {turns}" + (" and (select count(*) from recurring.s) < 60" if use_rec else "")
        q = (f"with recursive {outer_cte}"
             f"s(k, i, il, ll, sl, st, mp) as ("
             f"select i::bigint, 0::bigint, {il0}, {ll0}, {sl0}, {st0}, {mp0} from range({rows}) t(i) "
             f"union all "
             f"select s.k, s.i + 1, {il1}, {ll1}, {sl1}, {st1}, {mp1} from s where {stop}) "
             f"select k, i, il::varchar, ll::varchar, sl::varchar, st::varchar, mp::varchar{outer_tail} from s order by all")
    elif mode == "union":
        if cyclic:
            mod_i = R.randint(3, 6)
            q = (f"with recursive {outer_cte}"
                 f"s(k, i, il, ll, sl, st, mp) as ("
                 f"select i::bigint, 0::bigint, {il0}, {ll0}, {sl0}, {st0}, {mp0} from range({rows}) t(i) "
                 f"union "
                 f"select s.k, (s.i + 1) % {mod_i}, {il1}, {ll1}, {sl1}, {st1}, {mp1} from s) "
                 f"select k, i, il::varchar, ll::varchar, sl::varchar, st::varchar, mp::varchar{outer_tail} from s order by all")
        else:
            q = (f"with recursive {outer_cte}"
                 f"s(k, i, il, ll, sl, st, mp) as ("
                 f"select i::bigint, 0::bigint, {il0}, {ll0}, {sl0}, {st0}, {mp0} from range({rows}) t(i) "
                 f"union "
                 f"select s.k, s.i + 1, {il1}, {ll1}, {sl1}, {st1}, {mp1} from s cross join range(2) dup(d) where s.i < {turns}) "
                 f"select k, i, il::varchar, ll::varchar, sl::varchar, st::varchar, mp::varchar{outer_tail} from s order by all")
    elif mode == "using_key_union":
        q = (f"with recursive {outer_cte}"
             f"s(k, i, il, ll, sl, st, mp) using key (k) as ("
             f"select i::bigint, 0::bigint, {il0}, {ll0}, {sl0}, {st0}, {mp0} from range({rows}) t(i) "
             f"union "
             f"select s.k, s.i + 1, {il1}, {ll1}, {sl1}, {st1}, {mp1} from s where s.i < {turns}) "
             f"select k, i, il::varchar, ll::varchar, sl::varchar, st::varchar, mp::varchar{outer_tail} from s order by all")
    else:
        q = (f"with recursive {outer_cte}"
             f"s(k, i, il, ll, sl, st, mp) using key (k) as ("
             f"select i::bigint, 0::bigint, {il0}, {ll0}, {sl0}, {st0}, {mp0} from range({rows}) t(i) "
             f"union all "
             f"select s.k, s.i + 1, {il1}, {ll1}, {sl1}, {st1}, {mp1} from s where s.i < {turns}) "
             f"select k, i, il::varchar, ll::varchar, sl::varchar, st::varchar, mp::varchar{outer_tail} from s order by all")

    workers = 1 if (idx % 3 == 0) else 4
    mem = ["--memory", "100"] if (idx % 5 == 0) else []
    return q, ["--workers", str(workers), *mem]

def theirs(q):
    try:
        return [["NULL" if v is None else str(v) for v in r] for r in duckdb.connect().execute(q).fetchall()]
    except duckdb.Error as e:
        return "error: " + str(e)[:200]

def ours(item):
    q, opts = item
    p = subprocess.run([BIN, "--no-init", "--temp", TMPDIR, *opts, q], capture_output=True, text=True, timeout=120)
    if p.returncode:
        return "error: " + p.stderr[:300]
    return [[v or "NULL" for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:]]

TMPDIR = tempfile.mkdtemp(prefix="nested-rec-")
items = [gen(i) for i in range(N)]
bad = refused = 0
try:
    with ThreadPoolExecutor(4) as pool:
        want = [theirs(q) for q, _ in items]
        for (q, opts), w, g in zip(items, want, pool.map(ours, items)):
            if isinstance(w, str):
                refused += 1
                continue
            if g != w:
                bad += 1
                if bad <= 5:
                    print("BAD", opts, q, "\n  duckdb  ", str(w)[:400], "\n  iceblood", str(g)[:400])
finally:
    subprocess.run(["rm", "-rf", TMPDIR], check=False)
print(f"{N} queries, {refused} that DuckDB refuses, {bad} different")
sys.exit(bad > 0 or refused * 2 > N)
