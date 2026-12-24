"""decode.py DIR BINARY... [-- CASE...]: nanoseconds a row for each file of make.py, one worker, best of 4, with
all rows, then with 50%, 10% and 1% of them passing a scattered filter. DuckDB runs the same with one thread. Ends with an
error when an answer differs."""
import os, re, subprocess, sys, time
import duckdb

ROWS = 8e6
args, cases = sys.argv[2:], []
if "--" in args:
    args, cases = args[:args.index("--")], args[args.index("--") + 1:]
folder = os.path.abspath(sys.argv[1])
cases = cases or sorted(x[:-8] for x in os.listdir(folder) if x.endswith(".parquet"))
con = duckdb.connect()
con.execute("SET threads = 1")
bad = 0


def duck(sql):
    best = 1e9
    for _ in range(4):
        start = time.perf_counter()
        rows = con.execute(sql).fetchall()
        best = min(best, time.perf_counter() - start)
    return best * 1e9 / ROWS, float(rows[0][0])


def ice(binary, sql):
    # 1 MB of cache, as cached pages would hide the decoding.
    p = subprocess.run([binary, "--no-init", "--workers", "1", "--cache-memory", "1", "--repeat", "4", sql], capture_output=True, text=True)
    times = [int(x) for x in re.findall(r"time_us=(\d+)", p.stdout + p.stderr)]
    if not times:
        sys.exit(sql + "\n" + p.stdout + p.stderr)
    return min(times) * 1e3 / ROWS, float(p.stdout.split("\n")[1])


print(f"{'file':17}{'engine':26}" + "".join(f"{x:>8}" for x in ("all", "50%", "10%", "1%")))
for case in cases:
    value = "sum(length(v))" if case.startswith("s_") else "sum(v)"
    sqls = [f"SELECT {value} FROM '{folder}/{case}.parquet'{w}" for w in ("", " WHERE f < 500", " WHERE f < 100", " WHERE f < 10")]
    want = [duck(s) for s in sqls]
    print(f"{case:17}{'duckdb':26}" + "".join(f"{x:8.2f}" for x, _ in want), flush=True)
    for binary in args:
        got = [ice(binary, s) for s in sqls]
        print(f"{'':17}{os.path.basename(binary):26}" + "".join(f"{x:8.2f}" for x, _ in got), flush=True)
        for s, (_, a), (_, b) in zip(sqls, want, got):
            if abs(a - b) > 1e-6 * abs(a):
                bad += 1
                print("DIFFERS", s, a, b)
sys.exit(bad > 0)
