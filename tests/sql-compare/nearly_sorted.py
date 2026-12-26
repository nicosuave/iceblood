"""Sorts and windows by integers that are nearly sorted, against DuckDB.

    nearly_sorted.py ICEBLOOD SEED [ROUNDS]

Each file has a column that rises, but for some places: neighbors that are swapped, short stretches in another order, rows that come late, repeated
values, nulls; spread over all rows or all in a small part of them. Runs that ascend are only put in order, not sorted, so one missed run gives rows
out of order. ORDER BY is checked as printed, windows by their numbers, with one to four workers and little memory too.
"""

import os
import random
import subprocess
import sys
import tempfile

import duckdb

BINARY, SEED = os.path.abspath(sys.argv[1]), int(sys.argv[2])
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 6
R = random.Random(SEED)
D = duckdb.connect()


def one(*xs):
    return R.choice(xs)


def ours(sql, *options):
    r = subprocess.run([BINARY, *options, sql], capture_output=True, text=True, timeout=170)
    if r.returncode:
        raise RuntimeError(f"{r.returncode} {r.stderr[:300]}")
    return r.stdout


bad = done = 0
with tempfile.TemporaryDirectory() as folder:
    for n in range(ROUNDS):
        rows = one(70_000, 200_000, 1_000_000, 2_000_000)
        part = one(rows, 65_536, 40_000, 3000)
        first, every, size = R.randrange(max(rows - part, 1)), one(7, 110, 150, 230, 1000, 9000), one(2, 2, 3, 17, 300)
        # Where x falls in a disturbed place, i goes to another one near it.
        disturbed = f"i BETWEEN {first} AND {first + part} AND i % {every} < {min(size, every)}"
        moved = one(f"i // {every} * {every} + {min(size, every) - 1} - i % {every}", f"i // {every} * {every} + {min(size, every) - 1} - i % {every}", f"i + {one(5000, 100_000)}", f"i - {one(40, 3000)}", "NULL", f"i // {size} * {size}")
        path = f"{folder}/{n}.parquet"
        D.execute(f"COPY (SELECT ({one('i', 'i * 1000003 - 9000000000', 'i * 2')})::BIGINT AS x, (hash(i) % {one(3, 40, 5000)})::INTEGER AS g, i AS y FROM (SELECT CASE WHEN {disturbed} THEN {moved} ELSE i END AS i FROM range({rows}) t(i))) TO '{path}' (ROW_GROUP_SIZE {one(20_000, 122_880, 500_000)})")
        about = f"{rows} rows, {disturbed}: {moved}"
        for sql in ("SELECT x FROM {} ORDER BY x", "SELECT g, x FROM {} ORDER BY g, x", "SELECT x, g FROM {} WHERE g <> 1 ORDER BY x NULLS FIRST, g"):
            options = ["--workers", one("1", "2", "4"), *one([], [], ["--memory", "64"], ["--memory", "8"])]
            out = f"{folder}/out.csv"
            with open(out, "w") as f:
                f.write("\n".join(line for line in ours(sql.format(f"'{path}'"), *options).splitlines() if not line.startswith("time_us")))
            D.execute(f"COPY ({sql.format(repr(path))}) TO '{folder}/want.csv' (NULLSTR 'NULL')")
            done += 1
            with open(out) as a, open(f"{folder}/want.csv") as b:
                got, want = a.read().split(), b.read().split()
            if got != want:
                bad += 1
                k = next((i for i, (p, q) in enumerate(zip(got, want)) if p != q), min(len(got), len(want)))
                print("BAD", *options, sql, about, "\n  from line", k, "want", want[k : k + 3], "got", got[k : k + 3], "lines", len(want), len(got), flush=True)
        distinct = D.execute(f"SELECT count(*) = count(DISTINCT x) FROM '{path}'").fetchone()[0]
        for call in ("row_number() OVER (ORDER BY x)", "sum(g) OVER (ORDER BY x ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)", "row_number() OVER (PARTITION BY g ORDER BY x)", "lag(x, 3) OVER (PARTITION BY g ORDER BY x)", "count(*) OVER (ORDER BY x RANGE BETWEEN 100 PRECEDING AND 100 FOLLOWING)"):
            # Rows with equal keys are in any order, so only the frame that takes them together can be compared then.
            if not distinct and "RANGE" not in call:
                continue
            options = ["--workers", one("1", "2", "4"), *one([], [], ["--memory", "64"], ["--memory", "8"])]
            sql = f"SELECT x, g, {call} AS w FROM '{path}'"
            done += 1
            ours(f"COPY ({sql}) TO '{folder}/out.parquet'", *options)
            wrong = D.execute(f"SELECT count(*), any_value(q::VARCHAR) FROM (({sql}) EXCEPT ALL FROM '{folder}/out.parquet') q").fetchone()
            os.remove(f"{folder}/out.parquet")
            if wrong[0]:
                bad += 1
                print("BAD", *options, sql, about, "\n  only DuckDB", wrong, flush=True)
        os.remove(path)
print(f"{SEED}: {ROUNDS} files, {done} queries, {bad} bad")
sys.exit(bad > 0)
