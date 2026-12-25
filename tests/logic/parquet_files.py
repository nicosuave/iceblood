#!/usr/bin/env python3
"""Reads each Parquet file of DuckDB's test data with iceblood and with DuckDB and compares all values, row by row.

    parquet_files.py BINARY SOURCES [--duckdb duckdb]

SOURCES is DuckDB's source tree, which suite.py fetches. Files of more than 50,000 rows are left out. Prints the files that
differ, or that only one of the two can read. Not every line is a mistake: times of day in UTC are TIME here and TIMETZ in DuckDB.
"""
import argparse
import collections
import concurrent.futures
import csv
import io
import pathlib
import re
import subprocess

import pyarrow.parquet

csv.field_size_limit(10**9)
FRACTION = re.compile(r"-?(?=.*[.e])\d*\.?\d+(e[+-]?\d+)?")


def rows(command, sql, **how):
    """The rows of `sql` in order of their text, or None and the start of the error."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=60, **how)
    except subprocess.TimeoutExpired:
        return None, "no answer within 60 s"
    if done.returncode or not done.stdout:
        return None, done.stderr[:150].replace("\n", " ")
    lines = csv.reader(io.StringIO(re.sub(r"^time_us=.*\n?", "", done.stdout, flags=re.M)))
    return sorted(["%.10g" % float(v) if FRACTION.fullmatch(v) else v for v in row] for row in list(lines)[1:]), ""


def compare(options, path):
    try:
        if pyarrow.parquet.ParquetFile(path).metadata.num_rows > 50_000:
            return "too large", ""
    except Exception:  # Both engines are asked about files that PyArrow refuses.
        pass
    sql = f"select * from read_parquet('{path}')"
    ours, why = rows([options.binary, "--file", "/dev/stdin"], sql, input=sql)
    theirs, why_not = rows([options.duckdb, "-no-init", "-csv", "-nullvalue", "NULL"], sql, input=sql)
    if ours is None or theirs is None:
        return ("refused by both", "") if ours is theirs else ("only DuckDB reads", why) if ours is None else ("only iceblood reads", why_not)
    if ours == theirs:
        return "same", ""
    apart = [pair for a, b in zip(ours, theirs) for pair in zip(a, b) if pair[0] != pair[1]]
    return "different", f"{len(ours)} and {len(theirs)} rows, {apart[:2]}"[:250]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary")
    parser.add_argument("sources", type=pathlib.Path)
    parser.add_argument("--duckdb", default="duckdb")
    options = parser.parse_args()
    data = options.sources / "data"
    files = sorted(p for p in data.rglob("*.parquet") if p.stat().st_size < 3_000_000)
    counts = collections.Counter()
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        for path, (result, why) in zip(files, pool.map(lambda p: compare(options, p), files)):
            counts[result] += 1
            if why:
                print(f"{result}: {path.relative_to(data)}: {why}")
    print(", ".join(f"{n} {what}" for what, n in counts.most_common()))


if __name__ == "__main__":
    main()
