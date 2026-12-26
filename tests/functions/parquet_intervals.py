#!/usr/bin/env python3
"""Checks INTERVAL columns of Parquet files against DuckDB.

    parquet_intervals.py BINARY [--seed N] [--files N]

Random intervals and nulls, flat and in lists, structs and maps, few distinct ones or many, go through files in both directions: each
engine reads what the other wrote, whole and with filters, groups and sorts. Both cut off what is less than a millisecond.
"""

import argparse
import os
import random
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import duckdb

QUERIES = [
    "SELECT id, i::VARCHAR a, l::VARCHAR b, s::VARCHAR c, m::VARCHAR d FROM {f} ORDER BY id",
    "SELECT datepart('month', i) a, datepart('day', i) b, datepart('hour', i) c, count(*) n FROM {f} GROUP BY ALL ORDER BY ALL",
    "SELECT count(*) n FROM {f} WHERE i > INTERVAL 5 DAY",
    "SELECT count(*) n FROM {f} WHERE i = INTERVAL 1 MONTH OR i = INTERVAL 24 HOUR",
    "SELECT count(*) n FROM {f} WHERE i IS NULL",
    "SELECT count(DISTINCT i) n, epoch(max(i)) b, epoch(min(i)) c FROM {f}",
    "SELECT id FROM {f} WHERE id % 7 = 3 AND i < INTERVAL 40 DAY ORDER BY id",
]


def interval(r, few):
    if few:
        return r.choice(["INTERVAL 1 MONTH", "INTERVAL 24 HOUR", "INTERVAL 1 DAY", "INTERVAL 0 DAY", "INTERVAL 30 DAY"])
    months, days = r.choice([0, 0, 1, r.randrange(500), r.randrange(2**31)]), r.choice([0, 0, r.randrange(40), r.randrange(2**30)])
    us = r.choice([0, r.randrange(86_400_000_000), r.randrange(2**32) * 1000, r.randrange(10**15), 999])
    return f"to_months({months}) + to_days({days}) + to_microseconds({us})"


def rows(r, n):
    few = r.random() < 0.4
    nulls = r.choice([0, 0.1, 0.5])
    one = lambda: "NULL::INTERVAL" if r.random() < nulls else interval(r, few)
    return ", ".join(
        f"({k}, {one()}, {r.choice(['NULL', '[]::INTERVAL[]', f'[{one()}, {one()}]'])}, {{'x': {one()}, 'y': {k}}}, MAP {{'k': {one()}}})" for k in range(n)
    )


def ask(binary, sql):
    p = subprocess.run([binary, "--no-init", "--mode", "tabs"], input=sql + ";\n", capture_output=True, text=True, timeout=100)
    if p.returncode != 0:
        return "error: " + p.stderr.strip()[-300:]
    return [x.split("\t") for x in p.stdout.split("\n")[1:] if x and not x.startswith("time_us=")]


def text(v):
    return "NULL" if v is None else str(int(v)) if isinstance(v, float) and v == int(v) else str(v)


def file(k, seed, folder, binary):
    r = random.Random(seed * 1009 + k)
    db = duckdb.connect()
    db.execute("SET threads = 1")
    made = f"SELECT id + 1000 * r AS id, i, l, s, m FROM (VALUES {rows(r, r.choice([1, 20, 120]))}) t(id, i, l, s, m), range({r.choice([1, 1, 30])}) x(r)"
    options = f"(COMPRESSION {r.choice(['snappy', 'zstd', 'uncompressed'])}, ROW_GROUP_SIZE {r.choice([2048, 100000])}, PARQUET_VERSION {r.choice(['v1', 'v2'])})"
    theirs, ours, bad = os.path.join(folder, f"d{k}.parquet"), os.path.join(folder, f"i{k}.parquet"), []
    db.execute(f"COPY ({made}) TO '{theirs}' {options}")
    # What comes out of a file goes into the next one by another way than what a query made.
    source = made if k % 2 == 0 else f"SELECT * FROM '{theirs}'"
    wrote = ask(binary, f"COPY ({source}) TO '{ours}' {options}")
    if isinstance(wrote, str):
        return [f"{theirs} can't be copied: {wrote}"]
    for q in QUERIES:
        want = [[text(v) for v in row] for row in db.execute(q.format(f=f"'{theirs}'")).fetchall()]
        for who, got in [
            ("iceblood on DuckDB's file", ask(binary, q.format(f=f"'{theirs}'"))),
            ("DuckDB on iceblood's file", [[text(v) for v in row] for row in db.execute(q.format(f=f"'{ours}'")).fetchall()]),
        ]:
            if not isinstance(got, str):
                got = [[x[:-2] if x.endswith(".0") else x for x in row] for row in got]
            if got != want:
                first = next(((a, b) for a, b in zip(got, want) if a != b), (len(got), len(want))) if isinstance(got, list) else got
                bad.append(f"file {k}, {who}: {q}\n    {first}")
    return bad


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--files", type=int, default=80)
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="iceblood-intervals-") as folder, ThreadPoolExecutor(4) as pool:
        bad = [x for xs in pool.map(lambda k: file(k, a.seed, folder, os.path.abspath(a.binary)), range(a.files)) for x in xs]
    for x in bad[:12]:
        print("DIFFERENT", x)
    print(f"{a.files} files, {len(QUERIES) * 2} queries each, {len(bad)} different")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
