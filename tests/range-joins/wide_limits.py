# wide_limits.py BIN SEED N [SHARE]: random joins whose range limits, OR branches and keys pass 64 bits, alone and in UNION ALL, against DuckDB.
# A SHARE of the queries (default 0.7) joins under 20 to 100 MB of `--memory`, so that build sides are split on disk, and has one to three values
# past 64 bits among up to 300,000 rows. Each query is written by CREATE TABLE AS or COPY, whose row groups the workers fill on their own, or read.
import collections, os, random, subprocess, sys, tempfile, threading
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
SHARE = float(sys.argv[4]) if len(sys.argv) > 4 else 0.7
ROWS = 20_000
MOST = 3_000_000  # a query with more rows is left out
R = random.Random(SEED)
C = R.choice
TMP = tempfile.TemporaryDirectory()
T = TMP.name
db = duckdb.connect()
db.execute("set threads = 2; set memory_limit = '4GB'; set TimeZone = 'UTC'")

E63 = 2**63
WIDE = [str(v) for v in (E63 - 1, E63, -E63, -E63 - 1, E63 + 5, 10**30, -(10**30), 0, 1, 2**64, 2**64 + 3, -(2**64))]
TABLES = ["big", "small", "far", "wide", "spans"]


def save(name, select, group=122880):
    db.execute(f"copy ({select}) to '{T}/{name}.parquet' (row_group_size {group})")
    db.execute(f"create or replace view {name} as from '{T}/{name}.parquet'")


# ---- Small joins of every kind, values past 64 bits anywhere ----


def column(kind, span):
    """A random column: h HUGEINT, m DECIMAL(38,2), b BIGINT, i INTEGER, d DOUBLE."""
    small = f"((hash(i * {R.randint(1, 10**6)} + {R.randint(0, 999)}) % {span})::bigint - {span // 3})"
    wide = f"case hash(i + {R.randint(0, 99)}) % {len(WIDE)} {' '.join(f'when {k} then {v}::hugeint' for k, v in enumerate(WIDE))} end"
    rare = f"hash(i * {R.randint(1, 10**6)} + 7) % 100000 < {C([0, 100, 2000, 50000])}"
    value = {
        "h": f"case when {rare} then {wide} else {small} end::hugeint",
        "m": f"case when {rare} then ({wide})::decimal(38,2) else {small}::decimal(38,2) + 0.25 * (i % 4) end::decimal(38,2)",
        "b": f"case when {rare} then {E63 - 1} - (i % 3) else {small} end::bigint",
        "i": f"{small}::integer",
        "d": f"{small}::double",
    }[kind]
    return f"case when hash(i + {R.randint(0, 999)}) % {C([7, 50, 1000])} = 0 then null else {value} end"


def make_small(name, rows):
    span = C([20, 1000, max(50, rows // 2)])
    columns = ", ".join(f"{column(k, span)} {k}{n}" for k in "hmbid" for n in (1, 2))
    save(name, f"select i id, {columns} from range({rows}) t(i)", C([2048, 5000, 122880]))


def col(side, kinds="hmbi"):
    return f"{side}.{C(kinds)}{C('12')}"


def equal():
    kind = C("hmbi")
    return f"a.{kind}{C('12')} = b.{C([kind, kind, C('hmbi')])}{C('12')}"


def limit():
    return C([
        f"{col('a')} {C(['<', '<=', '>', '>='])} {col('b')}",
        f"{col('a')} between {col('b')} and {col('b')}",
        f"{col('b')} between {col('a')} and {col('a')} + {C(['1', '5', C(WIDE) + '::hugeint'])}",
        f"{col('a')} + 1 > {col('b')}",
    ])


def condition():
    return C([
        lambda: f"{equal()} and {limit()}",
        lambda: f"({equal()} or {equal()})",
        lambda: f"({equal()} or {equal()}) and {limit()}",
        lambda: f"{equal()} and {limit()} and {limit()}",
        lambda: f"{col('a')} between {col('b')} and {col('b')} and a.id % {C([7, 31])} = b.id % {C([7, 31])}",
        equal,
    ])()


def small_join():
    join = C(["join", "join", "left join", "semi join", "anti join", "full join", "right join"])
    left, right = C([("big", "small"), ("small", "big")])
    y = "null::bigint" if join in ("semi join", "anti join") else "b.id"
    where = C(["", "", f" where a.id % {R.randint(2, 5)} = 0", f" where a.h1 > {C(WIDE)}::hugeint"]) if join not in ("full join", "right join") else ""
    return f"select a.id x, a.m1 m, {y} y from {left} a {join} {right} b on {condition()}{where}"


# ---- Joins that spill, beside range joins that meet a few limits past 64 bits ----


def make_spilled():
    rows, build = C([60_000, 150_000, 300_000]), C([60_000, 200_000])
    at = [(R.randrange(rows), C(WIDE)) for _ in range(C([1, 2, 3]))]

    def rare():
        null = f"when hash(i + {R.randint(0, 99)}) % {C([9, 5000])} = 0 then null"
        return f"(case {' '.join(f'when i = {i} then {v}::hugeint' for i, v in at)} {null} else hash(i * {R.randint(1, 999)}) % 20000 end)::{C(['decimal(38,0)', 'decimal(38,2)', 'hugeint'])}"

    save("far", f"""select i id, case when i % {C([3, 5, 100])} > 0 then (hash(i) % {build})::{C(['bigint', 'integer'])} end k,
        (hash(i + 1) % {build * 2})::integer n, i::integer i1, {rare()} g, {rare()} g2 from range({rows}) t(i)""")
    save("wide", f"select i id, i * {C([1, 1, 2])} k, md5(i::varchar) || md5((i + 1)::varchar) v from range({build}) t(i)")
    save("spans", f"select i id, (i * 100)::decimal(38,0) lo, (i * 100 + {C([99, 99, 50, 150])})::decimal(38,0) hi from range(200) t(i)")


def spilled_join():
    joins, text = [], "'x'"
    for i, kind in enumerate(C(["e", "er", "re", "err", "r", "eer"])):
        if kind == "e":
            joins.append(f"{C(['left join', 'left join', 'join', 'full join'])} wide e{i} on l.{C(['k', 'n', 'id', 'i1'])} = e{i}.k")
            text = f"substr(e{i}.v, 1, 30) || e{i}.v" if text == "'x'" else text
        else:
            on = C(["l.g between z.lo and z.hi", "l.g >= z.lo and l.g < z.hi + 1", "z.lo <= l.g2 and z.hi >= l.g2",
                    "(l.g = z.lo or l.g2 = z.hi)", "l.g between z.lo and z.hi and l.g2 > z.lo"]).replace("z.", f"r{i}.")
            joins.append(f"{C(['left join', 'left join', 'join'])} spans r{i} on {on}")
        last = f"{kind}{i}.id"
    return f"select l.id x, length({text})::decimal(38,2) + coalesce(l.g % 1000, 3) m, {last} y from far l {' '.join(joins)}"


def digest(rows):
    return f"""select count(*) n, count(x) nx, count(y) ny, coalesce(sum(x::hugeint * 3 + coalesce(y, 5) * 7), 0)::varchar s,
        coalesce(sum((x * 31 + coalesce(y, 11)) % 1009), 0)::varchar t, count(distinct m) m from {rows}"""


def expected(sql):
    """DuckDB's digest, or None for a query that it refuses, takes over 6 s for or that gives too many rows."""
    timer = threading.Timer(6, db.interrupt)
    timer.start()
    try:
        row = db.execute(digest(f"(select * from ({sql}) limit {MOST})")).fetchone()
    except duckdb.Error:
        return None
    finally:
        timer.cancel()
    return ",".join(map(str, row)) if row[0] < MOST else None


seen, bad = collections.Counter(), 0
for i in range(N):
    if i % 10 == 0:
        make_small("big", C([ROWS, ROWS // 4]))
        make_small("small", C([30, 500, 3000]))
        make_spilled()
    spills = R.random() < SHARE
    sql = " union all ".join((spilled_join if spills else small_join)() for _ in range(C([1, 2, 2, 3])))
    how = C(["create", "copy", "read"])
    memory = ["--memory", C(["20", "30", "45", "60", "100"])] if spills else C([[], [], ["--memory", "150"]])
    options = [*memory, *C([[], [], ["--workers", "1"], ["--workers", "2"]])]
    want = expected(sql)
    if want is None:
        seen["left out"] += 1
        continue
    with tempfile.TemporaryDirectory(dir=T) as folder:
        script = "".join(f"create temp view {t} as from '{T}/{t}.parquet'; " for t in TABLES) + {
            "create": f"create table made as {sql}; {digest('made')}",
            "copy": f"copy ({sql}) to '{folder}/made.parquet'; {digest(f'{chr(39)}{folder}/made.parquet{chr(39)}')}",
            "read": digest(f"({sql})"),
        }[how]
        p = subprocess.run([BIN, "--no-init", "--folder", folder, "--temp", folder, "--mode", "csv", *options, script], capture_output=True, text=True, timeout=180)
    if p.returncode and ("out of range" in p.stderr or "can't be spilled" in p.stderr):
        seen["refused"] += 1  # a sum past DECIMAL(38) that DuckDB never computed, or too little memory
        continue
    told = "\n".join(line for line in p.stderr.split("\n") if not line.startswith("time_us"))
    got = told[-400:] if p.returncode else next((line for line in reversed(p.stdout.split("\n")) if line.count(",") == 5), "no answer")
    if p.returncode or got != want:
        bad += 1
        print(f"BAD {i} {how} {options}\n  {sql}\n  got  {got}\n  want {want}", flush=True)
        continue
    seen["equal"] += 1
    seen["spilled"] += spills
print(f"seed {SEED}: {dict(seen)}, {bad} bad")
sys.exit(bad > 0 or N >= 20 and seen["equal"] < N // 2)
