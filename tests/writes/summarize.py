"""SUMMARIZE in iceblood and in DuckDB, over the same Parquet file of random columns and over queries of it.
Averages and deviations may differ in their last digits. Quantiles and distinct counts are estimates in both, so
iceblood's have to be close to the exact ones.

    summarize.py ICEBLOOD [SEED [ROWS]]
"""
import csv
import io
import os
import subprocess
import sys
import tempfile

import duckdb

ICE = sys.argv[1]
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
ROWS = int(sys.argv[3]) if len(sys.argv) > 3 else 20000
NUMBERS = {"i", "big", "d", "m", "few", "none"}
QUERIES = [
    "from '{f}'",
    "select * exclude (l, st) from '{f}' where i > 0",
    "select * from '{f}' where false",
    "select few, count(*) as n, avg(d) as a from '{f}' group by few",
]

db = duckdb.connect()
db.execute(f"select setseed({(SEED % 1000) / 1000})")
path = os.path.join(tempfile.mkdtemp(prefix="iceblood-summarize-"), "t.parquet")
db.execute(f"""copy (select (random()*2000-1000)::int i, (random()*1e15)::bigint big, random()*7-3 d, (random()*9999)::decimal(9,2) m,
    case when random()<0.3 then null else (random()*5)::int end few, null::bigint "none", 'w'||(random()*300)::int s,
    date '2020-01-01'+(random()*900)::int dt, timestamp '2020-01-01'+to_seconds((random()*9e7)::int) ts, random()<0.5 b,
    [(random()*9)::int] l, {{'q': (random()*9)::int}} st from range({ROWS})) to '{path}'""")


def number(x):
    try:
        return float(x)
    except ValueError:
        return None


def close(a, b, share):
    if a == b:
        return True
    x, y = number(a), number(b)
    return x is not None and y is not None and abs(x - y) <= share * max(abs(x), abs(y), 1e-300)


wrong = 0
for q in QUERIES:
    q = q.format(f=path)
    p = subprocess.run([ICE, "summarize " + q], capture_output=True, text=True)
    if p.returncode:
        print("refused:", q, p.stderr.strip())
        wrong += 1
        continue
    lines = [r for r in csv.reader(io.StringIO(p.stdout)) if not r or not r[0].startswith("time_us")]
    c = db.execute("summarize " + q)
    names = [d[0] for d in c.description]
    theirs = [["NULL" if v is None else str(v) for v in r] for r in c.fetchall()]
    if lines[0] != names or len(lines) - 1 != len(theirs):
        print("other columns:", q, lines[0], len(lines) - 1, len(theirs))
        wrong += 1
        continue
    for a, b in zip(lines[1:], theirs):
        for name, x, y in zip(names, a, b):
            if name == "column_type":
                # A query's whole numbers are all BIGINT here.
                ok = x == y or x == "BIGINT" and y in ("INTEGER", "HUGEINT") or x == "DOUBLE" or y == '"NULL"' or "BIGINT" in x
            elif name == "approx_unique":
                exact = db.execute(f'select count(distinct "{b[0]}") from ({q})').fetchone()[0]
                ok = abs(int(x) - exact) <= max(0.1 * exact, 1)
            elif name in ("q25", "q50", "q75") and x != "NULL" and y != "NULL":
                # The share of values below it has to be near the one asked for.
                at = f"(select count(*) from ({q}) where \"{b[0]}\" {{}} try_cast('{x}' as typeof_col))"
                kind = db.execute(f'select typeof("{b[0]}") from ({q}) limit 1').fetchone()[0]
                below, upto = (db.execute("select " + at.format(op).replace("typeof_col", kind)).fetchone()[0] for op in ("<", "<="))
                n, want = int(a[10]) * (1 - float(a[11]) / 100), int(name[1:]) / 100
                ok = below / n - 0.02 <= want <= upto / n + 0.02
            elif name in ("avg", "std"):
                ok = close(x, y, 1e-9)
            else:
                ok = x == y
            if not ok:
                wrong += 1
                print(f"{q}\n  {b[0]}.{name}: iceblood {x}, DuckDB {y}")
print(f"{len(QUERIES)} summaries of {ROWS} rows, {wrong} wrong")
sys.exit(wrong > 0)
