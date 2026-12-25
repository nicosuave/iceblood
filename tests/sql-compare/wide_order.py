"""wide_order.py BIN SEED N: random windows and ORDER BY over numbers past 64 bits and UUIDs, in tables large enough that all workers rank them,
against DuckDB. Upper and lower halves take few or many values each, and some are null."""
import os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
C = R.choice
c = duckdb.connect()
file = tempfile.mkdtemp() + "/t.parquet"
bad = 0


def shown(rows):
    return [",".join("" if x is None else str(x) for x in row) for row in rows]


for _ in range(N):
    n, tops, lows = C([70000, 150000]), C([1, 5, 1000, 10**9]), C([1, 7, 10**9])
    value = f"((hash(range, 1) % {tops})::hugeint - {tops // 2}) * 18446744073709551616 + (hash(2, range) % {lows}) * {C([1, 18446744073])}"
    kind = C([f"({value})::decimal(38, 0)", f"({value})::decimal(38, 0)", f"md5((hash(range) % {C([5, 60000, 10**9])})::varchar)::uuid"])
    c.execute(f"copy (select range id, case when hash(range) % {C([7, 1000000007])} = 3 then null else {kind} end h, "
              f"range % {C([1, 13, 5000])} g from range({n})) to '{file}' (format parquet)")
    order = C(["h", "h desc", "h nulls first", "h desc nulls last", "g, h desc"])
    q = C([f"select count(*), sum(r * (id % 1009)) from (select id, row_number() over (partition by g order by {order}, id) r from '{file}')",
           f"select count(*), sum(r * (id % 1009)) from (select id, dense_rank() over (order by {order}) r from '{file}')",
           f"select id, h from '{file}' order by {order}, id limit 40 offset {n // 2}"])
    want = shown(c.execute(q).fetchall())
    p = subprocess.run([BIN, "--no-init", "--workers", str(C([2, 3, 8])), q], capture_output=True, text=True)
    got = [x.replace("NULL", "") for x in p.stdout.strip().split("\n")[1:]]
    if got != want:
        bad += 1
        print("BAD", q, kind, got[:2], want[:2], p.stderr[-300:])
print(seed, "queries", N, "bad", bad)
sys.exit(bad > 0)
