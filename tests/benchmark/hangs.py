"""hangs.py ICEBLOOD LAKE.. [--rounds N] [--workers 2,3,8] [--limit S] [--queries 1,22]: queries that don't end.

Runs every TPC-H or TPC-DS query (by the name of the lake) in new processes over the object store of AWS_ENDPOINT_URL, twice in each
process, so with cold and with cached data. Reports runs that exceed the limit, fail, or return other rows than the first run did.
Exits with 1 if there are any. LAKE is a folder of tables in the store, such as lake/tpcds-sf10-plain. The default limit of 30 s is far
above the slowest query at SF10; raise it for bigger lakes. `s3sim` with a TTFB of 20 ms shows races that local files don't.
"""
import argparse, math, subprocess, sys, tempfile

import duckdb

import tpch

p = argparse.ArgumentParser()
p.add_argument("iceblood")
p.add_argument("lakes", nargs="+")
p.add_argument("--rounds", type=int, default=3)
p.add_argument("--workers", default="2,3,8")
p.add_argument("--limit", type=float, default=30)
p.add_argument("--queries", default="")
p.add_argument("--extensions", help="DuckDB's extension folder, for the query texts")
a = p.parse_args()
db = duckdb.connect(config={"extension_directory": a.extensions} if a.extensions else {})


def values(text):
    """The rows in a fixed order, as fields: numbers with a decimal point as floats."""
    return [[float(x) if x.replace(".", "", 1).lstrip("-").isdigit() and "." in x else x for x in row.split(",")] for row in sorted(text.splitlines())]


def same(x, y):
    """Sums of floats depend on the order of the rows, so their last digits may differ."""
    return len(x) == len(y) and all(len(r) == len(s) and all(math.isclose(u, v, rel_tol=1e-9) if isinstance(u, float) and isinstance(v, float) else u == v for u, v in zip(r, s))
                                    for r, s in zip(x, y))


workers = a.workers.split(",")
only = [int(q) for q in a.queries.split(",") if q]
bad = runs = 0
for lake in a.lakes:
    suite = "tpcds" if "tpcds" in lake else "tpch"
    db.execute(f"LOAD {suite}")
    texts = [(q, sql) for q, sql in tpch.queries(db, tpch.scale_in(lake) if suite == "tpch" else 1, suite).items() if not only or q in only]
    first = {}
    for n in range(a.rounds):
        for q, sql in texts:
            w = workers[n % len(workers)]
            with tempfile.NamedTemporaryFile("w", suffix=".sql") as f:
                f.write(sql)
                f.flush()
                try:
                    r = subprocess.run([a.iceblood, "--no-init", "--folder", f"s3://{lake}", "--workers", w, "--repeat", "2", "--file", f.name],
                                       capture_output=True, text=True, timeout=a.limit)
                    rows = values(r.stdout)
                    wrong = r.stderr.strip()[-200:] if r.returncode else "" if same(first.setdefault(q, rows), rows) else "other rows than in the first run"
                except subprocess.TimeoutExpired:
                    wrong = f"no end after {a.limit:g} s"
            runs += 1
            if wrong:
                bad += 1
                print(f"{lake} Q{q}, {w} workers, round {n + 1}: {wrong}", flush=True)
        print(f"{lake}: round {n + 1} of {a.rounds} done", flush=True)
print(f"{runs} runs, {bad} bad")
sys.exit(bad > 0)
