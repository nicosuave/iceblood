"""level_types.py BIN SEED N [BIN2 ..]: random WITH queries that several groupings read, as grouping_levels.py, over what that lacks: keys and
aggregates of many types with nulls, NaN and -0, sums past 64 bits, unions, windows, DISTINCT and empty inputs as the shared query, readers in scalar
subqueries, IN and EXISTS, and little memory. Against DuckDB."""
import collections, os, random, shutil, subprocess, sys, tempfile
import duckdb
BINS, seed, N = [os.path.abspath(x) for x in [sys.argv[1], *sys.argv[4:]]], int(sys.argv[2]), int(sys.argv[3])
R, W, C = random.Random(seed), tempfile.mkdtemp(prefix="levels-"), duckdb.connect()
C.execute(f"""create table t as select i::bigint id, case when i % 9 > 0 then (hash(i,1) % 50)::int end a, case when i % 7 > 0 then 'K' || hash(i,2) % 9 end b, (hash(i,3) % 4000)::bigint * 5000000000 c,
 case when i % 100 = 0 then 'nan'::double when i % 10 = 0 then -0.0 when i % 11 = 0 then 0.0 when i % 6 = 0 then null else (hash(i,4) % 8)::double end f, (hash(i,5) % 2) = 0 e, date '2024-01-01' + (hash(i,6) % 40)::int d,
 (hash(i,7) % 100000)::decimal(18,3) / 8 m, case when i % 3 = 0 then null else (hash(i,8) % 1000)::int - 500 end y, (hash(i,9) % 100)::smallint z, 9000000000000000000 - i g from range(120000) r(i)""")
C.execute(f"copy t to '{W}/t.parquet' (row_group_size 20000)"); C.execute("create table u as select range k, 'n' || range % 3 n from range(9)"); C.execute(f"copy u to '{W}/u.parquet'")
KEYS = ["a", "b", "c", "f", "e", "d", "z", "n", "a + 1", "upper(b)", "a is null", "coalesce(a, 0)", "nullif(b, 'K1')", "month(d)", "f + 1", "concat(b, a)"]
AGGS = ["count(*)", "count(y)", "count(b)", "sum(m)", "sum(y)", "sum(z)", "sum(g)", "avg(m)", "avg(y)", "min(b)", "max(b)", "min(f)", "max(f)", "min(d)", "max(e)", "sum(y) filter (e)", "min(b) filter (y > 0)", "avg(z) filter (a = 3)", "sum(y * 2)", "max(g)", "sum(case when e then y end)", "sum(m) filter (b is null)", "max(m)", "min(c)"]
SHARED = ["select t.*, u.n from t left join u on t.a % 12 = u.k", "select t.*, u.n from t join u on t.a % 12 = u.k where t.y is not null", "select *, 'n' || z n from t where id % 2 = 0 union all select *, b n from t where id % 3 = 0", "select * from (select t.*, row_number() over (partition by b order by id) n from t) where n < 9000", "select t.*, null::varchar n from t where id < 0", "select t.*, u.n from t cross join (select min(n) n from u) u", "select distinct a, b, c % 1000000000000 c, f, e, d, m, y, z, g, 'x' n from t"]
def reader(keys):
    aggs = R.sample(AGGS, R.randrange(0 if keys else 1, 4)); cs = [f"{x} c{i}" for i, x in enumerate(keys + aggs)]
    q = f"select {', '.join(cs)} from j" + (f" group by {', '.join(keys)}" if keys else "")
    if keys and R.random() < .2: q += R.choice([" having count(*) > 40", f" having max(y) > {R.randrange(500)}"])
    if keys and R.random() < .1: q = f"select * from ({q}) where c0 is not null"
    return q, len(cs)
def query():
    top = R.sample(KEYS, R.randrange(1, 4))
    rs = [reader(top)] + [reader(R.sample(top, R.randrange(1, len(top) + 1))) for _ in range(R.choice([1, 1, 2, 3]))]
    R.shuffle(rs); j = R.choice(SHARED); gs = ", ".join(f"g{i} as ({q})" for i, (q, _) in enumerate(rs))
    return R.choice([
      lambda: f"with j as ({j}), {gs} select g0.*, g1.* from g0 {R.choice(['join', 'left join', 'full join'])} g1 on g0.c0::varchar {R.choice(['=', 'is not distinct from'])} g1.c0::varchar" + "".join(f" cross join (select count(*) x{i}, max(c0::varchar) y{i} from g{i}) h{i}" for i in range(2, len(rs))),
      lambda: f"with j as ({j}), {gs} " + " union all ".join(f"select {i} q, " + ", ".join(f"c{k}::varchar v{k}" if k < n else f"null v{k}" for k in range(7)) + f" from g{i}" for i, (_, n) in enumerate(rs)),
      lambda: f"with j as ({j}), {gs} select *, " + ", ".join(f"(select max(c0::varchar) from g{i}) s{i}" for i in range(1, len(rs))) + " from g0",
      lambda: f"with j as ({j}), {gs} select * from g0 where c0::varchar in (select c0::varchar from g1)" + "".join(f" and exists (select 1 from g{i} where g{i}.c0::varchar = g0.c0::varchar)" for i in range(2, len(rs))),
    ])()
bad, seen = 0, collections.Counter()
def norm(v):
    if isinstance(v, float): return format(v + 0.0, ".9g")
    if isinstance(v, str):
        try: return format(float(v) + 0.0, ".9g")
        except ValueError: return v
    return str(v)
for i in range(N):
    q = query()
    try:
        # Few keys of a joined pair of large groupings would give millions of rows.
        if C.execute(f"select count(*) from ({q})").fetchone()[0] > 300000: seen["too large"] += 1; continue
        want = C.execute(q).fetchall()
    except duckdb.Error as e: seen["refused by DuckDB"] += 1; continue
    f = q.replace("from t", f"from '{W}/t.parquet' t").replace("join u ", f"join '{W}/u.parquet' u ").replace("from u)", f"from '{W}/u.parquet')")
    plans = [subprocess.run([BINS[0], "--no-init", "--explain", *x, f], capture_output=True, text=True).stdout for x in ([], ["--without", "fuse"])]; seen["fused"] += plans[0] != plans[1]
    for b in BINS:
        how = R.choice([[], [], ["--memory", "60"], ["--memory", "20", "--workers", "8"]])
        r = subprocess.run([b, "--no-init", *how, f"copy ({f}) to '{W}/o.parquet'"], capture_output=True, text=True, timeout=200)
        if r.returncode:
            if "out of memory" in r.stderr: seen["oom"] += 1; continue
            bad += 1; print("ERROR", i, how, r.stderr[-300:], f, flush=True); continue
        got = C.execute(f"from '{W}/o.parquet'").fetchall(); count = lambda rows: collections.Counter(tuple(map(norm, x)) for x in rows)
        a, z = count(got), count(want); seen["same" if a == z else "DIFFERENT"] += 1
        if a != z: bad += 1; print("DIFFERENT", i, how, len(got), len(want), list((a - z))[:2], list((z - a))[:2], f, flush=True)
shutil.rmtree(W); print(seed, dict(seen), bad, "bad")
sys.exit(bad > 0)
