"""Times a filtered sum over a Parquet file with tens of thousands of pages, all of which fit in the page cache.

    python3 tests/benchmark/kept_pages.py ICEBLOOD [OTHER_ICEBLOOD] [--rows 60000000] [--rounds 4]

Row groups of 6,144 rows give 60 million rows about 39,000 pages in four columns, as many as TPC-H Q6 reads at SF100. Prints for each program
the median of the third and fourth run, which are the first with cached pages, and of all later ones, and fails if the answers differ.
"""
import argparse
import os
import re
import statistics
import subprocess
import tempfile

import duckdb

MAKE = """COPY (SELECT (hash(i) % 50 + 1)::DECIMAL(12, 2) AS quantity, (hash(i + 1) % 10000000 / 100)::DECIMAL(12, 2) AS price,
    (hash(i + 2) % 11 / 100)::DECIMAL(12, 2) AS discount, DATE '1992-01-01' + (hash(i + 3) % 2526)::INTEGER AS day
    FROM range({rows}) t(i)) TO '{path}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 6144)"""
QUERY = """SELECT sum(price * discount) FROM read_parquet('{path}') WHERE day >= DATE '1994-01-01' AND day < DATE '1995-01-01'
    AND discount BETWEEN 0.05 AND 0.07 AND quantity < 24"""


def main():
    a = argparse.ArgumentParser()
    a.add_argument("programs", nargs="+")
    a.add_argument("--rows", type=int, default=60_000_000)
    a.add_argument("--rounds", type=int, default=4)
    a.add_argument("--workers", default="4")
    o = a.parse_args()
    times, answers = {p: ([], []) for p in o.programs}, set()
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "t.parquet")
        duckdb.connect().execute(MAKE.format(rows=o.rows, path=path))
        for r in range(o.rounds):
            for p in o.programs[:: 1 if r % 2 else -1]:
                cmd = [os.path.abspath(p), "--no-init", "--workers", o.workers, "--repeat", "14", QUERY.format(path=path)]
                ran = subprocess.run(cmd, capture_output=True, text=True, check=True)
                answers.add(ran.stdout)
                ms = [int(t) / 1000 for t in re.findall(r"time_us=(\d+)", ran.stderr)]
                times[p][0].append(statistics.median(ms[2:4]))
                times[p][1].append(statistics.median(ms[4:]))
    for p, (early, late) in times.items():
        print(f"{p}: runs 3 and 4 {statistics.median(early):.1f} ms, later {statistics.median(late):.1f} ms")
    if len(answers) != 1:
        raise SystemExit(f"{len(answers)} different answers")


main()
