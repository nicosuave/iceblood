#!/usr/bin/env python3
"""Checks Parquet files in which several columns have the same name, or one that another gets for its own.

    repeated_names.py BINARY [--duckdb PATH] [--seed N] [--files N]

pyarrow writes the files: numbers, text, structs and lists called a, A, a_1, a_1_1 and the like, and a.b beside a
struct a with a field b. iceblood must give the columns the names that DuckDB gives them, and return the same rows: of
all columns, of each by its name below a filter that goes by its statistics, and of two such files put together by name.
Where the names of the second file are in another order, columns of one name have several types, which iceblood may
refuse and mustn't confuse.
"""

import argparse
import os
import random
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import pyarrow as pa
import pyarrow.parquet as pq

NAMES = ["a", "A", "a_1", "a_2", "b", "a_1_1", "B", "a.b"]


def column(r, i, rows, base):
    kind = r.randrange(5)
    if kind == 0:
        return pa.array([base + i * 10_000 + k for k in range(rows)], pa.int64())
    if kind == 1:
        return pa.array([f"s{base}_{i}_{k % 7}" for k in range(rows)])
    if kind == 2:
        return pa.array([None if k % 3 == 0 else base + i + k / 2 for k in range(rows)])
    if kind == 3:
        return pa.array([{"a": base + i * k, "b": [k]} for k in range(rows)])
    return pa.array([[i, base + k] for k in range(rows)])


def run(command, sql):
    done = subprocess.run(command, input=sql, capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        return ["error"], (done.stderr or done.stdout).strip()[:200]
    return [line for line in done.stdout.splitlines() if not line.startswith("time_us=")], ""


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def check(k, seed, folder, ours, duck):
    r = random.Random(seed * 100_003 + k)
    paths = []
    moved = r.random() < 0.3
    names = [r.choice(NAMES) for _ in range(r.randint(2, 7))]
    kinds = r.randrange(1 << 30)
    for part in range(2):
        rows = r.choice([1, 5, 3000])
        same = random.Random(kinds)
        paths.append(os.path.join(folder, f"{k}_{part}.parquet"))
        pq.write_table(pa.Table.from_arrays([column(same, i, rows, part * 1_000_000) for i in range(len(names))], names), paths[-1], row_group_size=1000)
        if part == 0 and moved:
            r.shuffle(names)
    one = f"'{paths[0]}'"
    both = f"read_parquet(['{paths[0]}', '{paths[1]}'], union_by_name = {r.choice(['true', 'false'])})"
    said, asked, refused = [], 0, 0
    for source in (one, both):
        told, _ = run(duck, f"SELECT column_name FROM (DESCRIBE FROM {source})")
        structs, _ = run(duck, f"SELECT column_name FROM (DESCRIBE FROM {source}) WHERE column_type LIKE 'STRUCT%)'")
        if told == ["error"]:
            continue
        columns = [line.strip('"') for line in told[1:]]
        queries = [f"SELECT column_name, column_type FROM (DESCRIBE FROM {source})"]
        texts = [f"{quoted(c)}::VARCHAR AS c{i}" for i, c in enumerate(columns)]
        queries.append(f"SELECT {', '.join(texts)} FROM {source} ORDER BY ALL LIMIT 20")
        queries.append(f"SELECT COLUMNS(*)::VARCHAR FROM {source} ORDER BY ALL LIMIT 20")
        for i, c in enumerate(columns):
            at, _ = run(duck, f"SELECT any_value(x) FROM (SELECT {quoted(c)}::VARCHAR AS x FROM {source} WHERE {quoted(c)} IS NOT NULL ORDER BY 1 DESC LIMIT 1)")
            literal = at[1].strip('"').replace("'", "''") if len(at) > 1 else ""
            queries.append(f"SELECT count(*), count({quoted(c)}), min({quoted(c)}), max({quoted(c)}) FROM {source}")
            # The field of a struct, which can be called like another column.
            if c in [line.strip('"') for line in structs[1:]]:
                queries.append(f"SELECT {quoted(c)}.b::VARCHAR AS b, {quoted(c)}.a AS a FROM {source} WHERE {quoted(c)}.a < 5000 ORDER BY ALL LIMIT 5")
            queries.append(f"SELECT {', '.join(texts)} FROM {source} WHERE {quoted(c)}::VARCHAR = '{literal}' ORDER BY ALL LIMIT 5")
            if not literal.startswith(("{", "[")) and literal != "NULL":
                queries.append(f"SELECT {', '.join(texts)} FROM {source} WHERE {quoted(c)} = '{literal}' ORDER BY ALL LIMIT 5")
        for q in queries:
            want, _ = run(duck, q)
            if want == ["error"]:
                continue
            got, why = run(ours, q)
            if got == ["error"] and source == both and moved:
                refused += 1
                continue
            asked += 1
            # Without the header, which quotes names in another way.
            if [x.replace('"', "") for x in got[1:]] != [x.replace('"', "") for x in want[1:]] or got == ["error"]:
                said.append(f"{names}: {q}\n    iceblood: {why or got[1:4]}\n    DuckDB:   {want[1:4]}")
    return asked, refused, said


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("--duckdb", default="duckdb")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--files", type=int, default=60)
    a = p.parse_args()
    ours = [os.path.abspath(a.binary), "--file", "/dev/stdin"]
    duck = [a.duckdb, "-no-init", "-csv", "-nullvalue", "NULL"]
    asked, refused, said = 0, 0, []
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(4) as pool:
        for n, no, bad in pool.map(lambda k: check(k, a.seed, folder, ours, duck), range(a.files)):
            asked += n
            refused += no
            said += bad
    for s in said[:10]:
        print(s)
    print(f"{asked} queries over {a.files} pairs of files, {len(said)} differ, {refused} refused for files of different types or names")
    sys.exit(1 if said else 0)


if __name__ == "__main__":
    main()
