#!/usr/bin/env python3
"""Compares what COPY with RETURN_STATS says of its files with DuckDB's answer for the same rows.

    copy_stats.py BINARY [--duckdb PATH] [--seed N] [--files N]

DuckDB makes rows of numbers, times, texts, blobs, reals with NaNs, and lists, structs and maps in each other, with
nulls at every level. Both engines copy them, some into directories, and both answers must have the same files, row
counts, partitions and, for each column and each list, map and struct, the same facts. The sizes of files, footers and
columns depend on the writer, and so does where long texts are cut: these are only looked at for being there.
iceblood's sizes are compared with the files.
"""

import argparse
import concurrent.futures
import json
import os
import random
import subprocess
import sys
import tempfile

SINGLE = {
    "TINYINT": "(random() * 200 - 100)::TINYINT", "INTEGER": "(random() * 1e6 - 5e5)::INTEGER", "BIGINT": "(random() * 1e15)::BIGINT",
    "UBIGINT": "18446744073709551615 - (random() * 1000)::UBIGINT", "UINTEGER": "(random() * 4294967295)::UINTEGER", "BOOLEAN": "random() < 0.5",
    "DECIMAL(9,2)": "(random() * 1000 - 500)::DECIMAL(9,2)", "DECIMAL(18,4)": "(random() * 1e9 - 5e8)::DECIMAL(18,4)",
    "FLOAT": "CASE WHEN random() < 0.05 THEN 'NaN'::FLOAT ELSE (random() * 100 + 1)::FLOAT END", "DOUBLE": "CASE WHEN random() < 0.05 THEN 'NaN'::DOUBLE ELSE random() * 100 + 1 END",
    "DATE": "DATE '1960-01-01' + (random() * 30000)::INT", "TIME": "TIME '01:02:03' + to_microseconds((random() * 1e9)::BIGINT)",
    "TIMESTAMP": "TIMESTAMP '1960-01-01' + to_microseconds((random() * 1e15)::BIGINT)", "TIMESTAMPTZ": "TIMESTAMPTZ '1960-01-01 00:00:00+00' + to_microseconds((random() * 1e15)::BIGINT)",
    "TIMESTAMP_NS": "make_timestamp_ns((random() * 1e18)::BIGINT)", "UUID": "md5(random()::VARCHAR)::UUID",
    "VARCHAR": "repeat(chr((65 + random() * 57)::INT), (random() * 9)::INT) || (random() * 99)::INT || '\"é'", "BLOB": "encode(chr((65 + random() * 57)::INT) || (random() * 99)::INT)",
}


def run(command, sql):
    done = subprocess.run(command, input=sql, capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout).strip()[:300])
    return done.stdout


def value(r, depth=0):
    """An expression for a random value, null at times."""
    kind = r.random()
    if depth > 2 or kind < 0.55:
        x = SINGLE[r.choice(list(SINGLE))]
    elif kind < 0.7:
        x = f"list_transform(range((random() * 3)::INT), lambda x{depth}: {value(r, depth + 1)})"
    elif kind < 0.9:
        x = "{" + ", ".join(f"'{n}': {value(r, depth + 1)}" for n in r.sample(["a", "B", "c d", 'q"e', "list", "element"], r.randint(1, 3))) + "}"
    else:
        x = f"map_from_entries(list_transform(range((random() * 3)::INT), lambda y{depth}: struct_pack(k := y{depth}::INT, v := {value(r, depth + 1)})))"
    return f"CASE WHEN random() >= {r.choice([0, 0.1, 0.3, 0.9])} THEN {x} END"


def told(command, sql, folder):
    out = run(command, f"""WITH s AS ({sql}) SELECT filename AS f, count AS n, file_size_bytes AS z, footer_size_bytes AS e, partition_keys::JSON AS p, extra_info['row_group_count']::VARCHAR AS g,
        map_keys(column_statistics)::JSON AS k, list_transform(map_values(column_statistics), lambda m: map_keys(m))::JSON AS fk, list_transform(map_values(column_statistics), lambda m: map_values(m))::JSON AS fv FROM s ORDER BY f""")
    files = {}
    for line in out.splitlines():
        row = json.loads(line)
        load = lambda x: json.loads(x) if isinstance(x, str) else x
        columns = {k: dict(zip(a, b)) for k, a, b in zip(load(row["k"]), load(row["fk"]), load(row["fv"]))}
        files[os.path.relpath(os.path.dirname(row["f"]), folder) if row["p"] else ""] = (int(row["n"]), load(row["p"]), row["g"], columns, row["f"], int(row["z"]), int(row["e"]))
    return files


def one(seed, folder, ours, duck):
    r = random.Random(seed)
    rows = r.choice([0, 1, 7, 3000])
    columns = [f"{value(r)} AS c{i}" for i in range(r.randint(1, 5))]
    data = os.path.join(folder, f"{seed}.parquet")
    run(duck, f"SELECT setseed({r.random():.6f}); COPY (SELECT i % 3 AS p, CASE WHEN i % 2 = 0 THEN 'x=/' || i % 4 END AS \"q r\", {', '.join(columns)} FROM range({rows}) t(i)) TO '{data}'")
    part = r.choice(["", "", ", PARTITION_BY (p)", ", PARTITION_BY (p, \"q r\")"])
    if rows == 0:
        part = ""
    answers = []
    for name, command in (("a", ours), ("b", duck)):
        to = os.path.join(folder, f"{seed}{name}")
        answers.append(told(command, f"COPY (FROM '{data}') TO '{to}' (FORMAT PARQUET, RETURN_STATS, ROW_GROUP_SIZE 2048{part})", to))
    mine, theirs = answers
    how = f"seed {seed}: {rows} rows{part}, " + ", ".join(columns)
    if mine.keys() != theirs.keys():
        return [f"{how}\n  files {sorted(mine)} and {sorted(theirs)}"]
    for key, (n, p, g, facts, file, size, footer) in mine.items():
        n2, p2, _, facts2, *_ = theirs[key]
        if (n, p) != (n2, p2):
            return [f"{how}\n  {(n, p)} and {(n2, p2)}"]
        with open(file, "rb") as f:
            whole = f.read()
        if (size, footer) != (len(whole), int.from_bytes(whole[-8:-4], "little")):
            return [f"{how}\n  {size} and {footer} bytes of {file}"]
        for side in (facts, facts2):
            for x in side.values():
                if "column_size_bytes" in x:
                    x["column_size_bytes"] = "some"
        if facts != facts2:
            return [f"{how}\n  {k}: {facts.get(k)}\n  {' ' * len(k)}  {facts2.get(k)}" for k in sorted(facts.keys() | facts2.keys()) if facts.get(k) != facts2.get(k)][:1]
    return []


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("binary")
    p.add_argument("--duckdb", default="duckdb")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--files", type=int, default=150)
    a = p.parse_args()
    ours = [a.binary, "--mode", "jsonlines"]
    duck = [a.duckdb, "-no-init", "-jsonlines"]
    wrong = 0
    with tempfile.TemporaryDirectory() as folder, concurrent.futures.ThreadPoolExecutor(4) as pool:
        for bad in pool.map(lambda s: one(s, folder, ours, duck), range(a.seed * 100_000, a.seed * 100_000 + a.files)):
            for line in bad:
                wrong += 1
                print(line)
    print(f"{a.files} copies, {wrong} with other facts")
    sys.exit(1 if wrong else 0)


main()
