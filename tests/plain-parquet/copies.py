"""Random queries whose result is written to a Parquet file, against DuckDB and against the rows the same query prints.

    copies.py ICEBLOOD SEED N [ICEBLOOD2 ..]     each query runs with one of the builds; ONLY=17 runs one and prints it

Large left sides go through left joins and joins that multiply rows, branches of a UNION ALL have NULL columns and other types, texts
and aggregates are in the result twice, with 2, 16 or 64 workers and at times too little memory. DuckDB reads the file back. No temporary
file may be left.
"""
import collections, os, random, subprocess, sys, tempfile
import duckdb

SEED, N = int(sys.argv[2]), int(sys.argv[3])
BUILDS = [os.path.abspath(x) for x in [sys.argv[1]] + sys.argv[4:]]
ONLY = int(os.environ.get("ONLY", -1))
D = tempfile.mkdtemp(prefix="copies-")
db = duckdb.connect()
db.execute("set memory_limit = '6GB'")
R = random.Random(SEED)
ROWS = R.choice([30000, 150000, 400000])
db.execute(f"select setseed({(SEED % 1000) / 1000})")
MANY = "md5((x * 7919 % 90001)::varchar)"
db.execute(f"""copy (select x::bigint id, (x * 7919 % {ROWS // 3})::bigint k, case when x % 13 > 0 then (x % 40)::int end few, case when x % 9 > 0 then {MANY} end s,
    'name-' || (x % 300) t, repeat('w', x::int % 50) || (x % 5000) w, (x % 977 / 4)::decimal(9, 2) d, date '2026-01-01' + (x % 200)::int dt, x % 3 = 0 b
    from range({ROWS}) r(x)) to '{D}/a.parquet' (row_group_size {R.choice([5000, 60000, 122880])})""")
db.execute(f"""copy (select (x * 31 % {ROWS // 2})::bigint k, (x % 45)::int few, case when x % 7 > 0 then {MANY} end s, 'name-' || (x % 400) t, x::int n, (x % 1000 / 8)::decimal(12, 3) d,
    {{'a': x::int, 'b': 'z' || (x % 60)}} st from range({ROWS // 4}) r(x)) to '{D}/b.parquet' (row_group_size {R.choice([3000, 40000])})""")
db.execute(f"copy (select (x % 60)::int few, 'name-' || (x % 350) t, 'q' || x % 90 q, x::bigint n from range(2000) r(x)) to '{D}/c.parquet'")
A, B, C = (f"'{D}/{x}.parquet'" for x in "abc")
COLS = {"a": ["id", "k", "few", "s", "t", "w", "d", "dt", "b"], "b": ["k", "few", "s", "t", "n", "d"], "c": ["few", "t", "q", "n"]}
TYPE = dict(id="i", k="i", few="i", s="t", t="t", w="t", d="n", dt="d", b="b", n="i", q="t")


def pick(r, sides, n):
    """`n` columns of the tables called `sides`, some of them twice."""
    all_ = [(s, c) for s in sides for c in COLS[s]]
    out = [r.choice(all_) for _ in range(n)]
    if r.random() < .5: out.append(r.choice(out))
    return out


def texts(r, sides): return [(s, c) for s in sides for c in COLS[s] if TYPE[c] == "t"]


def rows(r):
    """A FROM clause and the tables in it."""
    a = r.choice([A, A, A, f"(select * from {A} where id % {r.choice([2, 5])} > 0)"])
    how = r.choice(["left join", "left join", "join"])
    x = r.random()
    if x < .2: return f"{a} a", ["a"]
    if x < .5: return f"{a} a {how} {B} b on a.{(c := r.choice(['k', 's', 'k']))} = b.{c}" + r.choice(["", "", " and b.n % 3 = 0", " and a.id > b.n"]), ["a", "b"]
    # Few keys: every row has 30 or more matches.
    if x < .7: return f"(select * from {A} where id % {ROWS // 4000 + 1} = 0) a {how} {C} c on a.few = c.few" + r.choice(["", " and c.n > a.id % 900"]), ["a", "c"]
    if x < .85: return f"{a} a left join {B} b on a.k = b.k {how} (select t, min(q) q, max(few) few, count(*) n from {C} group by t) c on a.t = c.t", ["a", "b", "c"]
    return f"{a} a left join (select x.id, max(y.t) t, sum(y.n)::bigint n, max(y.few) few, max(y.s) s, min(y.k) k, max(y.d) d from {A} x join {B} y on x.k = y.k group by x.id) b on a.id = b.id", ["a", "b"]


def branch(r):
    f, sides = rows(r)
    kind = r.random()
    if kind < .5:
        got = pick(r, sides, r.randrange(2, 7))
        return [(f"{s}.{c}", TYPE[c]) for s, c in got], f"from {f}" + r.choice(["", "", f" where a.id % {r.choice([3, 10])} <> 1"])
    if kind < .8:
        # Texts and aggregates twice.
        keys = r.sample(texts(r, sides), r.choice([1, 1, 2]))
        q = [(f"{s}.{c}", "t") for s, c in keys]
        s, c = r.choice(texts(r, sides))
        aggs = [(f"max({s}.{c})", "t"), (f"min({s}.{c})", "t"), ("count(*)", "i"), ("sum(a.id)::bigint", "i"), (f"max({s}.{c}) || 'x'", "t"), (f"count(distinct {s}.{c})", "i"), ("max(a.dt)", "d"), ("sum(a.d)::decimal(18, 2)", "n")]
        q = q + [r.choice(q)] * r.randrange(3)
        more = [r.choice(aggs) for _ in range(r.randrange(1, 4))]
        q += more + [r.choice(more)]
        return q, f"from {f} group by {', '.join(f'{s}.{c}' for s, c in keys)}"
    s, c = r.choice(texts(r, sides))
    k = r.choice(["a.few", "a.t", "a.s"])
    over = f"over (partition by {k} order by a.id, {s}.{c})"
    q = [(f"{s}.{c}", "t"), (f"{s}.{c}", "t"), (f"max({s}.{c}) {over}", "t"), (f"min({s}.{c}) {over}", "t"), (f"dense_rank() {over}", "i"), (k, TYPE[k[2:]]), ("a.id", "i"), (f"max({s}.{c}) {over}", "t")]
    return r.sample(q, r.randrange(3, 8)), f"from {f}"


def query(r):
    if r.random() < .55:
        cols, tail = branch(r)
        # A name for each column, as a file needs.
        return f"select {', '.join(f'{x} c{i}' for i, (x, _) in enumerate(cols))} {tail}", [t for _, t in cols]
    parts = [branch(r) for _ in range(r.choice([2, 2, 3]))]
    width = min(len(c) for c, _ in parts)
    kinds = [parts[0][0][i][1] for i in range(width)]
    out = []
    for n, (cols, tail) in enumerate(parts):
        have = []
        for i, want in enumerate(kinds):
            fit = [x for x, t in cols if t == want]
            if n and r.random() < .3: have.append("null")
            elif not fit: have.append("null")
            else:
                x = r.choice(fit)
                have.append(f"{x}::decimal(18, 4)" if want == "n" and r.random() < .5 else f"{x}::hugeint" if want == "i" and r.random() < .2 else x)
        out.append(f"select {', '.join(f'{x} c{i}' for i, x in enumerate(have))} {tail}")
    if r.random() < .3: out[0], out[-1] = out[-1], out[0]
    return " union all ".join(out), kinds


def total(of):
    return db.execute(f"select count(*), sum(hash(x::varchar)::hugeint) from {of} x").fetchone()


said = collections.Counter()
bad = 0
for i in range(N):
    r = random.Random(f"{SEED}/{i}")
    q, kinds = query(r)
    if r.random() < .15: q = f"select * from ({q}) order by {', '.join(str(k + 1) for k in range(len(kinds)))}" + r.choice(["", " limit 5000"])
    if r.random() < .2: q = f"select c0, c0 again, c1, max(c1) over (partition by c0) m, max(c1) over (partition by c0) m2 from ({q})"
    build, workers = r.choice(BUILDS), r.choice([2, 16, 64])
    limit = r.choice([[], [], ["--memory", "256"], ["--memory", "64"]])
    options = r.choice(["", "", "(row_group_size 3000)", "(compression zstd)"])
    if ONLY >= 0 and i != ONLY: continue
    if ONLY >= 0: print(build, "--workers", workers, *limit, options, "\n" + q)
    try: want, rows_ = total(f"({q})"), 0
    except duckdb.Error as e: said["refused by DuckDB"] += 1; ONLY >= 0 and print(e); continue
    out, spill = f"{D}/out.parquet", f"{D}/spill"
    os.makedirs(spill, exist_ok=True)
    run = lambda sql, to=subprocess.PIPE: subprocess.run([build, "--no-init", "--mode", "csv", "--temp", spill, "--workers", str(workers), *limit, sql], stdout=to, stderr=subprocess.PIPE, text=True, timeout=180)
    try: p = run(f"copy ({q}) to '{out}' {options}")
    except subprocess.TimeoutExpired: bad += 1; print("HUNG", i, build, workers, limit, q, flush=True); continue
    if p.returncode:
        if limit and "memory" in p.stderr: said["out of memory"] += 1; continue
        bad += 1; print("FAILED", i, build, workers, limit, p.stderr[-400:], "\n", q, flush=True); continue
    # Types of the same value may differ, such as BIGINT and HUGEINT.
    types = [(x[0], x[1]) for x in db.execute(f"describe ({q})").fetchall()]
    casts = ", ".join(f'"{n}"::{t} "{n}"' for n, t in types)
    got = total(f"(select {casts} from read_parquet('{out}'))")
    if got != want: bad += 1; print("BAD file", i, build, workers, limit, options, got, want, "\n", q, flush=True)
    if left := os.listdir(spill) + [x for x in os.listdir(D) if x not in ("a.parquet", "b.parquet", "c.parquet", "out.parquet", "spill", "said.csv")]: bad += 1; print("LEFT", i, left, q, flush=True)
    if want[0] <= 300000:
        with open(f"{D}/said.csv", "w") as f: p = run(q, f)
        if p.returncode:
            if limit and "memory" in p.stderr: said["same file, rows out of memory"] += 1; continue
            bad += 1; print("FAILED rows", i, build, workers, limit, p.stderr[-400:], "\n", q, flush=True); continue
        told = db.execute(f"select count(*), sum(hash(x::varchar)::hugeint) from (select * from read_csv('{D}/said.csv', all_varchar = true, header = true, nullstr = 'NULL', quote = '\"', delim = ',')) x").fetchone()
        file = db.execute(f"select count(*), sum(hash(x::varchar)::hugeint) from (select {', '.join(f'\"{n}\"::{t}::varchar \"{n}\"' for n, t in types)} from read_parquet('{out}')) x").fetchone()
        if told != file: bad += 1; print("BAD rows", i, build, workers, limit, told, file, "\n", q, flush=True); continue
        said["file and rows same"] += 1
    else: said["file same"] += 1
print(SEED, dict(said), f"{bad} bad")
sys.exit(bad > 0)
