"""stored_nulls.py BIN SEED N [BIN2..]: random expressions of every kind over columns with nulls, whose rows are stored, against DuckDB.

A null's value has to be 0 in every batch: storing, grouping and comparing go by that. A kernel that leaves something else there gives
the right answer in a plain SELECT, and a value instead of the null once the row went through an outer join, DISTINCT, a grouping,
a sort or a LIMIT. So each expression is computed below one of these. A build of tiny.sh also checks each instruction's result."""
import csv, io, os, random, re, subprocess, sys
import duckdb

SEED, N = int(sys.argv[2]), int(sys.argv[3])
BINS = [sys.argv[1]] + sys.argv[4:]
R = random.Random(SEED)
db = duckdb.connect()
db.execute("set timezone='UTC'")

ZONES = ["America/Los_Angeles", "Asia/Kolkata", "Europe/Paris", "UTC", "Australia/Lord_Howe"]


def some(e):
    "`e` with nulls among its rows."
    seventh = re.sub(r"\bi\b", "7", e)
    return R.choice([f"case when i%{R.choice([2, 3, 5])}={R.choice([0, 1])} then {e} end", f"nullif({e},{seventh})", f"case when i>{R.randrange(40)} then {e} end", e])


def num(d):
    k = R.randrange(13 if d else 2)
    if k < 2: return some(R.choice(["i", "(i*37%11)", "(i-20)"]))
    a = num(d - 1)
    return [lambda: f"({a}+{num(d-1)})", lambda: f"({a}%{R.choice([3, 7])})", lambda: f"abs({a})", lambda: f"length({text(d-1)})", lambda: f"extract({R.choice(['hour','day','doy','epoch','isodow'])} from {stamp(d-1)})::bigint",
            lambda: f"epoch_us({stamp(d-1)})", lambda: f"date_diff('{R.choice(['hour','month','day'])}',{stamp(d-1)},{stamp(d-1)})", lambda: f"({a}::varchar)::bigint", lambda: f"try_cast({text(d-1)} as int)",
            lambda: f"[10,20,30]['{0}'::int+({a})%4]", lambda: f"({a}::double*1.5)::bigint"][k - 2]()


def stamp(d):
    k = R.randrange(9 if d else 2)
    if k < 2: return some("(timestamp '2020-03-28 20:00:00'+interval 1 hour*i)")
    a, z, y = stamp(d - 1), R.choice(ZONES), R.choice(ZONES)
    return [lambda: f"timezone('{z}',timezone('{y}',{a}))", lambda: f"timezone('{z}',({a})::timestamptz)", lambda: f"timezone('{z}',{a})::timestamp", lambda: f"date_trunc('{R.choice(['day','month','hour'])}',{a})",
            lambda: f"({a}+interval ({num(d-1)}%50) hour)", lambda: f"time_bucket(interval 5 hour,{a})", lambda: f"strptime(strftime({a},'%Y-%m-%d %H'),'%Y-%m-%d %H')"][k - 2]()


def text(d):
    k = R.randrange(13 if d else 2)
    if k < 2: return some(R.choice(["i::varchar", "chr((65+abs(i)%26)::int)", "'k'||(i%4)"]))
    a = text(d - 1)
    return [lambda: f"({a}||{text(d-1)})", lambda: f"upper({a})", lambda: f"md5({a})", lambda: f"strftime({stamp(d-1)},'%d %b %Y')", lambda: f"({num(d-1)}::varchar)", lambda: f"substr({a},2)", lambda: f"left({a},1)",
            lambda: f"regexp_replace({a},'[0-9]','x')", lambda: f"({stamp(d-1)}::varchar)", lambda: f"lpad({a},5,'*')", lambda: f"replace({a},'1','one')"][k - 2]()


def query():
    e, f = [R.choice([num, stamp, stamp, text])(R.choice([1, 2, 3])) for _ in range(2)]
    n, m = R.choice([10, 60, 5000]), R.choice([10, 50, 9000])
    a, b = f"(select i,{e} e from range({n}) t(i))", f"(select i+{R.choice([0, 3])} i,{f} f from range({m}) t(i))"
    return R.choice([
        f"select a.i,a.e,b.i,b.f from {a} a {R.choice(['left', 'right', 'full'])} join {b} b on a.i=b.i",
        f"select a.i,b.f from range({n}) a(i) left join {b} b on a.i=b.i and b.i%3<>1",
        f"select a.i,b.i,b.f from {a} a left join {b} b on a.i=b.i and a.e::varchar is distinct from b.f::varchar",
        f"select e,count(*),count(e) from {a} a group by e",
        f"select distinct e,e is null from {a} a",
        f"select e,i from {a} a order by e nulls first,i limit {R.choice([7, 8000])}",
        f"select count(e),count(distinct e),min(e),max(e) from (from {a} a limit 100000)",
        f"select a.i,b.i from {a} a join {a} b on a.e is not distinct from b.e and abs(a.i-b.i)<3",
        f"select i,lag(e) over (order by i) l,first_value(e) over (order by i rows 2 preceding) from {a} a",
        f"select e from {a} a union select f::varchar from {b} b".replace("select e", "select e::varchar e", 1),
    ])


bad = right = both = 0
for k in range(N):
    q = query()

    try:
        cur = db.execute("select columns(*)::varchar from (" + q + ")")
        want = sorted(tuple("NULL" if v is None else v for v in r) for r in cur.fetchall())
    except duckdb.Error as x:
        want, want_error = None, str(x)[:120].replace("\n", " ")
    # Rows as text, made by DuckDB's own rules on either side.
    p = subprocess.run([BINS[k % len(BINS)], "--no-init", "--workers", str(R.choice([1, 4])), "select columns(*)::varchar from (" + q + ")"], capture_output=True, text=True, timeout=120)
    if p.returncode:
        if want is None and "keeps a value" not in p.stderr: both += 1; os.environ.get("SHOW") and print("both", want_error, "|", p.stderr.strip()[:120]); continue
        bad += 1; print("BAD", k, q, "\n  ours fails:", p.stderr.strip()[:300], "| DuckDB:", "fails" if want is None else "ok"); continue
    lines = [r for r in csv.reader(io.StringIO(p.stdout)) if not (len(r) == 1 and r[0].startswith("time_us="))]
    got = sorted(tuple(r) or ("",) for r in lines[1:])
    if want is None: bad += 1; print("BAD", k, q, "\n  only DuckDB fails"); continue
    if got != want:
        bad += 1; d = [(x, y) for x, y in zip(got, want) if x != y][:3]
        print("BAD", k, q, "\n ", len(got), len(want), d); continue
    right += 1
print(f"seed {SEED}: {right} right, {both} both fail, {bad} bad")
sys.exit(bad > 0)
