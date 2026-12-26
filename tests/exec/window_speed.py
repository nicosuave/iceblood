#!/usr/bin/env python3
"""Times window functions over a Parquet file of numbers against DuckDB, and compares the results.

    window_speed.py BINARY [--rows N] [--runs N] [--only NAME ..] [--duckdb PATH]

The best of N runs of each, whole processes with the start. `lag_part` goes by the order of the file within partitions,
where DuckDB takes any order, and `lag_double` and `average` depend on the order of equal keys, so these may differ.
"""

import argparse
import os
import subprocess
import tempfile
import time

QUERIES = {
    "lag": "SELECT sum(v) FROM (SELECT lag(x) OVER () v FROM {t})",
    "lead_3": "SELECT sum(v) FROM (SELECT lead(x, 3) OVER () v FROM {t})",
    "lag_part": "SELECT sum(v) FROM (SELECT lag(x) OVER (PARTITION BY g) v FROM {t})",
    "lag_order": "SELECT sum(v) FROM (SELECT lag(x) OVER (ORDER BY x) v FROM {t})",
    "lag_double": "SELECT sum(v) FROM (SELECT lag(x) OVER (ORDER BY d) v FROM {t})",
    "lag_both": "SELECT sum(v) FROM (SELECT lag(x) OVER (PARTITION BY g ORDER BY x) v FROM {t})",
    "running": "SELECT max(v) FROM (SELECT sum(x) OVER (ROWS UNBOUNDED PRECEDING) v FROM {t})",
    "running_part": "SELECT count(v) FROM (SELECT sum(x) OVER (PARTITION BY g ROWS UNBOUNDED PRECEDING) v FROM {t})",
    "running_order": "SELECT max(v) FROM (SELECT sum(x) OVER (ORDER BY x) v FROM {t})",
    "running_both": "SELECT max(v) FROM (SELECT sum(x) OVER (PARTITION BY g ORDER BY x) v FROM {t})",
    "moving": "SELECT max(v) FROM (SELECT sum(x) OVER (ORDER BY x ROWS 6 PRECEDING) v FROM {t})",
    "average": "SELECT max(v) FROM (SELECT avg(d) OVER (PARTITION BY g ORDER BY x ROWS 6 PRECEDING) v FROM {t})",
    "greatest": "SELECT sum(v) FROM (SELECT max(x) OVER (ORDER BY x ROWS 100 PRECEDING) v FROM {t})",
    "number": "SELECT sum(v) FROM (SELECT row_number() OVER (PARTITION BY g ORDER BY x) v FROM {t})",
    "rank": "SELECT sum(v) FROM (SELECT rank() OVER (ORDER BY g) v FROM {t})",
    "ntile": "SELECT sum(v) FROM (SELECT ntile(100) OVER (ORDER BY x) v FROM {t})",
}


def best(command, runs):
    least = float("inf")
    for _ in range(runs):
        begin = time.monotonic()
        done = subprocess.run(command, capture_output=True, text=True, check=True)
        least = min(least, time.monotonic() - begin)
    return least * 1000, [line for line in done.stdout.splitlines() if not line.startswith("time_us=")][1:]


def main():
    a = argparse.ArgumentParser()
    a.add_argument("binary")
    a.add_argument("--rows", type=int, default=10_000_000)
    a.add_argument("--runs", type=int, default=4)
    a.add_argument("--only", nargs="*", default=list(QUERIES))
    a.add_argument("--duckdb", default="duckdb")
    o = a.parse_args()
    duck = [o.duckdb, "-no-init", "-csv", "-c"]
    with tempfile.TemporaryDirectory() as folder:
        t = f"'{folder}/t.parquet'"
        make = f"SELECT (hash(i) % 1001)::INTEGER x, i % 97 g, (hash(i + 1) % 1000003) / 7.0::DOUBLE d FROM range({o.rows}) r(i)"
        subprocess.run([*duck, f"COPY ({make}) TO {t}"], check=True, capture_output=True)
        print(f"{'query':14} {'iceblood':>8} {'DuckDB':>8}  ms, {o.rows:,} rows")
        for name in o.only:
            sql = QUERIES[name].format(t=t)
            ours, got = best([o.binary, "--no-init", "--mode", "csv", sql], o.runs)
            theirs, want = best([*duck, sql], o.runs)
            print(f"{name:14} {ours:8.0f} {theirs:8.0f}  {theirs / ours:.2f}x{'' if got == want else '  other result'}", flush=True)


main()
