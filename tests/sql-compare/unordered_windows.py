"""unordered_windows.py BIN SEED N: windows without an ORDER BY go by the order of the rows in a table or file, as in DuckDB. N random queries over an Iceberg table of several inserts and
deletes, its version 2 twin, Parquet files and CSV files, against DuckDB with that order written out."""
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice; db = duckdb.connect()
ALL = "ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"
CALLS = [("row_number()", ""), ("row_number()", ""), ("lag(v)", ""), ("lead(k, 2)", ""), ("first_value(k)", ALL), ("last_value(k)", ALL), ("nth_value(v, 3)", ALL), ("ntile(3)", ""),
    ("sum(v)", "ROWS UNBOUNDED PRECEDING"), ("sum(k)", "ROWS BETWEEN 2 PRECEDING AND 1 FOLLOWING"), ("max(v)", "ROWS 5 PRECEDING"), ("lag(v IGNORE NULLS)", "")]


def query():
    "One query twice: with the order left out, and written out."
    calls = [(*C(CALLS), C(["", "", "PARTITION BY k % 3"])) for _ in range(C([1, 1, 2, 3]))]; where = C(["", "", " WHERE k % 5 > 0", " WHERE v > 20", " WHERE k > 70000"])
    outer = C(["SELECT * FROM (@) q", "SELECT * FROM (@) q WHERE c0 < 10", "SELECT count(*), sum(c0 * k), count(DISTINCT c0) FROM (@) q", "SELECT * FROM (@) q WHERE k % 1000 < 3"])
    source = C(["T", "T", "(SELECT k, v FROM T WHERE k % 2 = 0) t", "(SELECT k + 0 AS k, v FROM T) t"])
    def text(order):
        made = ", ".join(f"{f} OVER ({p} {order} {ALL if frame == ALL and order else '' if frame == ALL else frame}) c{i}" for i, (f, frame, p) in enumerate(calls))
        return "SELECT COLUMNS(*)::varchar FROM (" + outer.replace("@", f"SELECT k, {made} FROM {source}{where}") + ")"
    return text(""), text("ORDER BY k")


def ours(d, q):
    p = subprocess.run([BIN, "--no-init", "--folder", d, q], capture_output=True, text=True, timeout=120)
    return p.stderr[:300] if p.returncode else sorted([r or [""] for r in csv.reader(io.StringIO(p.stdout))][1:])


bad = 0
with tempfile.TemporaryDirectory(prefix="iceblood-windows-") as d:
    os.mkdir(f"{d}/t"); made = []; at = 0
    db.execute("CREATE TABLE t(k BIGINT, v BIGINT)")
    for _ in range(R.randint(1, 6)):
        # A first file without a value would make `v` text in CSV.
        n = C([1, 10, 3000, 150000] if at else [10, 3000, 150000]); step = f"INSERT INTO @ SELECT range, CASE WHEN range % 7 > 0 THEN range * 7919 % 101 END FROM range({at}, {at + n})"; at += n
        made.append(step)
        if R.random() < .3: made.append(f"DELETE FROM @ WHERE k % {C([3, 11, 400])} = 1")
    for s in made: db.execute(s.replace("@", "t"))
    script = "".join(f"CREATE TABLE t{f}(k BIGINT, v BIGINT) WITH ('format-version' = '{f}'); " + "; ".join(made).replace("@", f"t{f}") + "; " for f in (2, 3))
    p = subprocess.run([BIN, "--no-init", "--folder", f"{d}/t", script], capture_output=True, text=True)
    if p.returncode: sys.exit(p.stderr[-1000:])
    half = at // 2; files = ["t2", "t3", f"'{d}/one.parquet'", f"'{d}/two*.parquet'", f"'{d}/one.csv'", f"'{d}/two*.csv'"]
    for kind, more in (("parquet", ", ROW_GROUP_SIZE 20000"), ("csv", "")):
        db.execute(f"COPY (SELECT * FROM t ORDER BY k) TO '{d}/one.{kind}' (FORMAT {kind}{more})")
        for i, w in enumerate((f"k < {half}", f"k >= {half}")): db.execute(f"COPY (SELECT * FROM t WHERE {w} ORDER BY k) TO '{d}/two{i}.{kind}' (FORMAT {kind}{more})")
    asked = []
    for _ in range(N):
        (mine, theirs), f = query(), C(files)
        asked.append((mine.replace(" T", " " + f), sorted([["NULL" if v is None else v for v in r] for r in db.execute(theirs.replace(" T", " t")).fetchall()])))
    with ThreadPoolExecutor(3) as pool:
        for (q, want), got in zip(asked, pool.map(lambda a: ours(f"{d}/t", a[0]), asked)):
            if got == want: continue
            bad += 1
            if bad <= 10: print("BAD", q, "\n   ", got if isinstance(got, str) else ([a for a in got if a not in want][:2], [a for a in want if a not in got][:2], len(got), len(want)), flush=True)
print(f"{SEED}: {N} queries over {len(made)} statements, {bad} bad"); sys.exit(bad > 0)
