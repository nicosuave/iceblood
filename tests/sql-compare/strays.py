"""strays.py BIN SEED N [BIN2 ..]: random queries that compute texts for rows most of which are dropped afterwards, over 2 million rows with
little memory, against DuckDB. The texts are read by filters and join conditions as well as kept in the result, by one name or several, from
few, many or repeated values, below windows, groups, sorts, unions, lists and further joins."""
import collections, os, random, shutil, subprocess, sys, tempfile
import duckdb

BIN, seed, N = [os.path.abspath(sys.argv[1]), *map(os.path.abspath, sys.argv[4:])], int(sys.argv[2]), int(sys.argv[3])
R, W, C = random.Random(seed), tempfile.mkdtemp(prefix="strays-"), duckdb.connect()
ROWS = R.choice([1000000, 2000000])
C.execute(f"""copy (select x::bigint id, (hash(x, 1) % 1000)::int k, (hash(x, 2) % 300000)::int g, case when x % 17 = 0 then null else 'Name ' || hash(x, 3) % 900000 end a,
  case when x // 400000 % 2 = 0 then 'Few ' || hash(x, 4) % 40 else md5(x::varchar) end b, 'T' || x // 50 c, case when x % 5 = 0 then '' else 'é' || hash(x, 6) % 100 || repeat('Z', (x % 40)::int) end d
  from range({ROWS}) r(x)) to '{W}/t.parquet' (row_group_size {R.choice([20480, 122880])})""")
C.execute(f"copy (select range k, 'P' || range % 13 p, (range % 10)::varchar || (range % 7) w from range(1000)) to '{W}/u.parquet'")
T, U = f"'{W}/t.parquet'", f"'{W}/u.parquet'"


def made():
    c = R.choice("abbcdd")
    return R.choice(["lower(t.{0})", "upper(t.{0})", "t.{0} || '-' || t.k", "coalesce(t.{0}, 'none')", "substr(t.{0}, 2)", "reverse(t.{0})", "replace(t.{0}, '1', 'one')", "lower(t.{0}) || t.c", "concat(t.a, t.{0})", "t.{0}", "case when t.k < 500 then lower(t.{0}) else t.c end",
                     "lpad((t.id % 90000)::varchar, 12, 'x')", "regexp_replace(t.{0}, '[0-9]', '#')"]).format(c)


def inner():
    x = [made() for _ in range(R.randrange(1, 4))]
    on = lambda e: R.choice([f"{e} like '%{R.randrange(100)}%'", f"{e} like '%' || v.p || '%'", f"length({e}) % 7 = v.i", f"contains({e}, v.p)", f"{e} < v.p"])
    cols = ", ".join(f"{e} s{i}" for i, e in enumerate((x * 3)[:3]))
    n = R.randrange(1, 6)
    v = "(values " + ", ".join(f"({i}, '{R.randrange(10, 99)}')" for i in range(n)) + ") v(i, p)"
    keep = R.choice(["", "", f" and t.k < {R.choice([20, 300])}", " and t.id % 3 = 0"])
    return R.choice([
        lambda: f"select t.id, t.k, t.g, v.i, {cols} from {T} t join {v} on {on(x[0])}{keep}",
        lambda: f"select t.id, t.k, t.g, v.i, {cols} from {T} t join {v} on {on(x[0])}{keep}",
        lambda: f"select t.id, t.k, t.g, u.k i, {cols} from {T} t join {U} u on t.k = u.k and {x[0]} like '%' || u.w || '%'{keep}",
        lambda: f"select t.id, t.k, t.g, coalesce(u.k, -1) i, {cols} from {T} t left join {U} u on t.k = u.k and contains({x[0]}, u.w) where length({x[-1]}) % 5 = 1{keep}",
        lambda: f"select t.id, t.k, t.g, 0 i, {cols} from {T} t where {x[0]} like '%{R.randrange(100)}%'{keep}",
        lambda: f"select t.id, t.k, t.g, 0 i, {cols} from {T} t where {x[0]} like '%7%' or {x[-1]} like '%{R.randrange(100)}%'",
        lambda: f"select id, k, g, i, s0, s1, s2 from (select t.id, t.k, t.g, 0 i, {cols} from {T} t) where s0 like '%{R.randrange(1000)}%'",
    ])()


def query():
    q = inner()
    return R.choice([
        lambda: f"select * from ({q})",
        lambda: f"select s0, s1, count(*) n, min(s2) m, max(id) x from ({q}) group by s0, s1",
        lambda: f"select s0, count(*) n, count(distinct s1) d, array_agg(id order by id)[1:3] l, list(s2 order by id) filter (where k < 50) f from ({q}) group by s0",
        lambda: f"select id, i, s0, row_number() over (partition by g order by s0 nulls last, id, i) r, lag(s1) over (partition by g order by id, i) p from ({q})",
        lambda: f"select distinct s0, s1 from ({q})",
        lambda: f"select id, i, s2, s0 from ({q}) order by s0 nulls last, id, i limit {R.choice([10, 5000, 200000])}",
        lambda: f"select q.id, q.i, q.s0, u.p from ({q}) q join {U} u on q.k = u.k and u.k < 700",
        lambda: f"with q as materialized ({q}) select a.id, a.i, a.s1, b.n from q a join (select s0, count(*) n from q group by s0) b on a.s0 = b.s0",
        lambda: f"select s0, s1, n from (select s0, s1, count(*) n from ({q}) group by 1, 2 union all select s1, s0, 1 from ({inner()}))",
        lambda: f"select s0, sum(n) n, max(m) m from (select g, s0, count(*) n, max(s1) m from ({q}) group by g, s0) group by s0",
        lambda: f"select k, i, arg_max(s0, (id, i)) a, min(s1) b, string_agg(s2, ',' order by id, i) filter (where g < 900) c from ({q}) group by k, i",
    ])()


bad, seen = 0, collections.Counter()
try:
    for i in range(N):
        q = query()
        if os.environ.get("ONLY", str(i)) != str(i): continue
        C.execute(f"create or replace temp table want as {q}")
        n = C.execute("select count(*) from want").fetchone()[0]
        for b in BIN:
            how = ["--workers", R.choice(["2", "4", "16"]), "--memory", R.choice(["100", "200", "400", "800"]), "--temp", f"{W}/s"]
            out = f"{W}/out.parquet"
            r = subprocess.run([b, "--no-init", *how, f"copy ({q}) to '{out}'"], capture_output=True, text=True, timeout=400)
            if r.returncode:
                seen["out of memory" if "out of memory" in r.stderr else "ERROR"] += 1
                if "out of memory" not in r.stderr: bad += 1; print("ERROR", os.path.basename(b), how, r.stderr[-300:], i, q, flush=True)
                continue
            d = C.execute(f"select (select count(*) from (from want except all from '{out}')), (select count(*) from (from '{out}' except all from want)), (select count(*) from '{out}')").fetchone()
            seen["same" if d == (0, 0, n) else "DIFFERENT"] += 1
            if d != (0, 0, n): bad += 1; print("DIFFERENT", os.path.basename(b), how, d, n, i, q, flush=True); print("  DuckDB", C.execute(f"from want except all from '{out}' limit 2").fetchall(), "\n  ours", C.execute(f"from '{out}' except all from want limit 2").fetchall())
finally: shutil.rmtree(W)
print(seed, dict(seen), bad, "bad")
sys.exit(bad > 0)
