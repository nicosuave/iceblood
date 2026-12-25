"""more_suites.py job|group|join DATA BIN [NAME...] [--repeat N] [--cold] [--binary NAME=PATH..]: the Join Order Benchmark and the H2O.ai db-benchmark
over local Parquet, iceblood against the duckdb package of this interpreter, both with their default settings.

  job    113 joins over 21 IMDB tables. DATA has NAME.parquet per table, QUERIES the files 1a.sql to 33c.sql of github.com/gregrahn/join-order-benchmark
         (--queries DIR). github.com/duckdb/duckdb-data, release v1.0, has the tables as job_NAME.parquet, one row group each; `more_suites_make.py
         imdb` writes them again with DuckDB's row groups and with the integers of the suite's schema.sql.
  group  the ten groupings of db-benchmark over DATA/G1_*.parquet (--table picks one), written by `more_suites_make.py group`.
  join   its five joins over DATA/J1_*_{x,small,medium,big}.parquet, written by `more_suites_make.py join`.

db-benchmark keeps each result as a table. Neither engine writes one here: the result is read by an aggregate over every column of it, the same SQL
for both. --whole compares the full results instead, written as Parquet, and times nothing.

Every query gets a new process, which creates views and then runs the query --repeat times: first is the first run, warm the median of the others,
both without process start and views. --cold drops the page cache before each process (needs root). Answers are compared in every process, floating
point to nine digits. Prints milliseconds, worst ratio first."""
import argparse
import glob
import json
import math
import os
import re
import statistics
import subprocess
import sys
import tempfile

HOST = """
import duckdb, json, sys, time
x = json.load(sys.stdin)
c = duckdb.connect()
c.execute("set enable_progress_bar=false")
for v in x["views"]: c.execute(v)
times = []
for _ in range(x["repeat"]):
    t = time.perf_counter(); rows = c.execute(x["query"]).fetchall(); times.append((time.perf_counter() - t) * 1000)
print(json.dumps({"times": times, "rows": [[None if v is None else str(v) for v in r] for r in rows]}))
"""
GROUP = dict(
    q1="select id1, sum(v1) as v1 from x group by id1",
    q2="select id1, id2, sum(v1) as v1 from x group by id1, id2",
    q3="select id3, sum(v1) as v1, avg(v3) as v3 from x group by id3",
    q4="select id4, avg(v1) as v1, avg(v2) as v2, avg(v3) as v3 from x group by id4",
    q5="select id6, sum(v1) as v1, sum(v2) as v2, sum(v3) as v3 from x group by id6",
    q6="select id4, id5, quantile_cont(v3, 0.5) as median_v3, stddev(v3) as sd_v3 from x group by id4, id5",
    q7="select id3, max(v1) - min(v2) as range_v1_v2 from x group by id3",
    q8="select id6, unnest(max(v3, 2)) as largest2_v3 from x where v3 is not null group by id6",
    q8w="select id6, v3 as largest2_v3 from (select id6, v3, row_number() over (partition by id6 order by v3 desc) as order_v3 from x where v3 is not null) sub_query where order_v3 <= 2",
    q9="select id2, id4, pow(corr(v1, v2), 2) as r2 from x group by id2, id4",
    q10="select id1, id2, id3, id4, id5, id6, sum(v3) as v3, count(*) as count from x group by id1, id2, id3, id4, id5, id6")
JOIN = dict(
    q1="select x.*, small.id4 as small_id4, v2 from x join small using (id1)",
    q2="select x.*, medium.id1 as medium_id1, medium.id4 as medium_id4, medium.id5 as medium_id5, v2 from x join medium using (id2)",
    q3="select x.*, medium.id1 as medium_id1, medium.id4 as medium_id4, medium.id5 as medium_id5, v2 from x left join medium using (id2)",
    q4="select x.*, medium.id1 as medium_id1, medium.id2 as medium_id2, medium.id4 as medium_id4, v2 from x join medium using (id5)",
    q5="select x.*, big.id1 as big_id1, big.id2 as big_id2, big.id4 as big_id4, big.id5 as big_id5, big.id6 as big_id6, v2 from x join big using (id3)")

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("suite", choices=["job", "group", "join"])
ap.add_argument("data")
ap.add_argument("bin")
ap.add_argument("names", nargs="*", help="queries, or for job families such as 13")
ap.add_argument("--queries", help="directory of the Join Order Benchmark's SQL files")
ap.add_argument("--table", default="", help="which G1_ or J1_ set, a part of its name")
ap.add_argument("--repeat", type=int, default=4)
ap.add_argument("--cold", action="store_true")
ap.add_argument("--whole", action="store_true")
ap.add_argument("--args", default="", help="more arguments of iceblood, such as '--cache-memory 0'")
ap.add_argument("--binary", action="append", default=[], metavar="NAME=PATH", help="another build of iceblood, timed in turns with BIN")
ap.add_argument("--no-duckdb", action="store_true")
ap.add_argument("--timeout", type=int, default=300)
ap.add_argument("--out", help="append every sample as JSON lines")
a = ap.parse_args()

if a.suite == "job":
    files = {os.path.basename(f)[:-8]: f for f in glob.glob(f"{a.data}/*.parquet")}
    texts = {os.path.basename(f)[:-4]: open(f).read().strip().rstrip(";") for f in glob.glob(f"{a.queries}/*.sql")}
    texts = {n: re.sub(r"\bat\b(?=\.|,|\s*$)", '"at"', q, flags=re.M) for n, q in texts.items() if re.fullmatch(r"\d+[a-f]", n)}  # Reserved in DuckDB.
    wanted = lambda n: not a.names or n in a.names or n[:-1] in a.names
    texts = {n: texts[n] for n in sorted(texts, key=lambda n: (int(n[:-1]), n)) if wanted(n)}
else:
    kind = {"group": "G1_", "join": "J1_"}[a.suite]
    found = [f for f in sorted(glob.glob(f"{a.data}/{kind}*.parquet")) if a.table in os.path.basename(f)]
    if a.suite == "group":
        files = {"x": found[0]}
    else:
        stem = found[0].rsplit("_", 1)[0]
        files = {n: f"{stem}_{n}.parquet" for n in ("x", "small", "medium", "big")}
    texts = {n: q for n, q in {"group": GROUP, "join": JOIN}[a.suite].items() if not a.names or n in a.names}
if not texts:
    sys.exit("no queries")


def views(query):
    return [f"create or replace temp view {n} as from read_parquet('{os.path.abspath(f)}')" for n, f in files.items() if re.search(rf"\b{n}\b", query)]


def consumed(query):
    """An aggregate over every column of the query's result."""
    import duckdb
    c = duckdb.connect()
    for v in views(query):
        c.execute(v)
    columns = c.execute(f"describe {query}").fetchall()
    return "select count(*), " + ", ".join(f'max("{n}")' if t == "VARCHAR" else f'sum("{n}")' for n, t, *_ in columns) + f" from ({query}) ans"


def fresh():
    if a.cold:
        os.sync()
        with open("/proc/sys/vm/drop_caches", "w") as f:
            f.write("3")


def iceblood(path, query, repeat):
    with tempfile.NamedTemporaryFile("w", suffix=".sql") as f:
        f.write(";\n".join(views(query) + [query]) + ";\n")
        f.flush()
        p = subprocess.run([path, *a.args.split(), "--no-init", "--mode", "tabs", "--repeat", str(repeat), "--file", f.name], capture_output=True, text=True, timeout=a.timeout)
    if p.returncode:
        return {"error": (p.stderr.strip() or p.stdout.strip())[-300:]}
    out = re.sub(r"^time_us=\d+\n", "", p.stdout, flags=re.M)
    times = [int(t) / 1000 for t in re.findall(r"^time_us=(\d+)$", p.stdout + "\n" + p.stderr, re.M)][-repeat:]
    return {"times": times, "rows": [[None if v == "NULL" else v for v in line.split("\t")] for line in out.split("Success\n")[-1].splitlines()[1:]]}


def duck(query, repeat):
    p = subprocess.run([sys.executable, "-c", HOST], input=json.dumps({"views": views(query), "query": query, "repeat": repeat}), capture_output=True, text=True, timeout=a.timeout)
    return {"error": p.stderr[-300:]} if p.returncode else json.loads(p.stdout)


def same(x, y):
    if x == y:
        return True
    try:
        return math.isclose(float(x), float(y), rel_tol=1e-9)
    except (TypeError, ValueError):
        return False


def equal(got, want):
    return len(got) == len(want) and all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(sorted(got, key=str), sorted(want, key=str)))


engines = {"iceblood": a.bin} | dict(b.split("=", 1) for b in a.binary)
bad = 0
if a.whole:
    import duckdb
    for n, q in texts.items():
        with tempfile.TemporaryDirectory() as d:
            r = iceblood(a.bin, f"copy ({q}) to '{d}/got.parquet' (format parquet)", 1)
            c = duckdb.connect()
            for v in views(q):
                c.execute(v)
            if "error" not in r:
                shown = ", ".join(f'round("{x}"::double, 6)' if t == "DOUBLE" else f'"{x}"' for x, t, *_ in c.execute(f"describe {q}").fetchall())
                c.execute(f"copy ({q}) to '{d}/want.parquet' (format parquet)")
                rows, sums = zip(*(c.execute(f"select count(*), sum(hash({shown})::hugeint) from '{d}/{f}.parquet'").fetchone() for f in ("got", "want")))
            ok = "error" not in r and rows[0] == rows[1] and sums[0] == sums[1]
            if not ok and "error" not in r and rows[0] == rows[1]:
                off = c.execute(f"select count(*) from (select {shown} from '{d}/got.parquet' except all select {shown} from '{d}/want.parquet')").fetchone()[0]
                r["error"] = f"{off} of {rows[0]} rows differ at six digits"
            bad += not ok
            print(f"{n:5}", f"{rows[0]} rows equal" if ok else "FAIL " + r.get("error", "wrong"), flush=True)
    sys.exit(bool(bad))

lines, log = [], open(a.out, "a") if a.out else None
for n, q in texts.items():
    q = q if a.suite == "job" else consumed(q)
    got = {}
    for name, run in [(e, lambda p=p: iceblood(p, q, a.repeat)) for e, p in engines.items()] + ([] if a.no_duckdb else [("duckdb", lambda: duck(q, a.repeat))]):
        fresh()
        try:
            got[name] = run()
        except subprocess.TimeoutExpired:
            got[name] = {"error": f"no answer within {a.timeout} s"}
        if log:
            log.write(json.dumps({"suite": a.suite, "query": n, "engine": name} | got[name]) + "\n")
            log.flush()
    ref = got["iceblood" if a.no_duckdb else "duckdb"]
    for name, r in got.items():
        if "error" in r or "rows" in ref and not equal(r["rows"], ref["rows"]):
            bad += 1
            print(f"FAIL {n} {name}: " + r.get("error", f"{r.get('rows')} instead of {ref.get('rows')}"), flush=True)
    if any("error" in r for r in got.values()):
        continue
    first = {e: r["times"][0] for e, r in got.items()}
    warm = {e: statistics.median(r["times"][1:] or r["times"]) for e, r in got.items()}
    lines.append((n, first, warm))
names = list(engines) + ([] if a.no_duckdb else ["duckdb"])
last = names[-1]
print("query".ljust(6) + "".join(f"{e + ' first':>18}{'warm':>8}" for e in names) + "   times faster, first and warm")
for n, first, warm in sorted(lines, key=lambda x: x[2][last] / x[2]["iceblood"]):
    print(n.ljust(6) + "".join(f"{first[e]:18.1f}{warm[e]:8.1f}" for e in names) + f"   {first[last] / first['iceblood']:.2f} {warm[last] / warm['iceblood']:.2f}")
for i, what in ((1, "first"), (2, "warm")):
    if lines:
        print(what, "total ms", {e: round(sum(x[i][e] for x in lines)) for e in names}, "geometric mean", round(statistics.geometric_mean(x[i][last] / x[i]["iceblood"] for x in lines), 2),
              "behind on", sum(x[i][last] < x[i]["iceblood"] for x in lines), "of", len(lines))
sys.exit(bool(bad))
