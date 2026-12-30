# distinct_large.py BIN SEED N [ROWS]: `count(DISTINCT x)` without GROUP BY over Parquet files of up to 3M rows, large enough that workers
# hand their values over and stop looking them up: whole numbers, doubles, decimals, timestamps and texts of many ranges, runs and orders,
# with nulls, filters, UNION ALL and small memory limits, against DuckDB.
import random
import subprocess
import sys
import tempfile

import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 3_000_000


def values(R, k, rows):
    """An expression over row number `i`. Those of mixed kind change their range after the first rows."""
    h = f"(hash(i // {R.choice([1, 1, 2, 9, 300])}, {k}) % {R.choice([3, 1000, 70000, 3_000_000, 9_000_000, 5_000_000_000, 10**15])})"
    off = R.choice([0, 0, -1000, -(10**12), 2**40, 2**31 - 1000])
    return R.choice([
        f"({off} + {h}::bigint)::bigint",
        f"({off} + i // {R.choice([1, 3, 50])} + ({h} % {R.choice([1, 4000])})::bigint)::bigint",
        f"(({h} % 2000000000)::bigint - 1000000000)::int",
        f"(1.0 + {h}::double * {R.choice(['1e-12', '1e-3', '1.5'])})::double",
        f"case when hash(i, 7) % {R.choice([3, 1000])} = 0 then -0.0::double when hash(i, 8) % 50 = 0 then 'nan'::double else ({h}::double - 500)::double end",
        f"case when i < {rows // 2} then {h} % 100 else {h} end::bigint",
        f"case when i < {R.choice([5000, 300000])} then 1.0 + i::double * 1e-13 else {h}::double end::double",
        f"'t' || {h}",
        f"({h} % 1000000000)::decimal(18, 2)",
        f"timestamp '2020-01-01' + to_microseconds({h}::bigint % 100000000000000)",
    ])


def queries(R, t):
    more = [
        f"select count(distinct x), count(*), count(x) from {t}",
        f"select count(distinct x), count(distinct g) from {t}",
        f"select count(distinct x) from {t} where w < {R.choice([1, 7])}",
        f"select count(distinct x) from (select x from {t} union all select x from {t} where w = 3)",
        f"select g % 3, count(distinct x) from {t} group by 1 order by 1",
        f"select count(distinct x), sum(distinct g) from {t}",
    ]
    return [f"select count(distinct x) from {t}"] + R.sample(more, 3)


bad = asked = 0
db = duckdb.connect()
for k in range(N):
    R = random.Random(SEED * 100003 + k)
    rows, files = R.randint(ROWS // 20, ROWS), R.choice([1, 3, 6])
    x = values(R, k, rows)
    if R.random() < 0.3:
        x = f"case when hash(i, 9) % {R.choice([2, 30, 5000])} = 0 then null else {x} end"
    options = f"row_group_size {R.choice([5000, 122880, 1000000])}{R.choice(['', ', dictionary_size_limit 1', ', parquet_version v2'])}"
    with tempfile.TemporaryDirectory(prefix="iceblood-distinct-") as d:
        for f in range(files):
            db.execute(f"copy (select {x} x, (hash(i, 4) % 50)::int g, i % 10 w from range({rows * f // files}, {rows * (f + 1) // files}) t(i)) to '{d}/{f}.parquet' ({options})")
        for q in queries(R, f"'{d}/*.parquet'"):
            flags = ["--workers", str(R.choice([1, 2, 4, 9, 18])), *R.choice([[], [], ["--memory", "60"], ["--memory", "200"]]), *R.choice([[], ["--cache-memory", "0"]])]
            p = subprocess.run([BIN, "--no-init", "--mode", "csv", *flags, q], capture_output=True, text=True, timeout=300)
            want = [",".join(map(str, row)) for row in db.execute(q).fetchall()]
            asked += 1
            if p.returncode or p.stdout.split("\n")[1:-1] != want:
                bad += 1
                print("BAD", k, *flags, "\n ", x, "\n ", q, "\n ", p.stdout.split("\n")[1:4], want[:3], p.stderr[-300:], flush=True)
print(f"seed {SEED}: {asked} queries, {bad} bad")
sys.exit(1 if bad else 0)
