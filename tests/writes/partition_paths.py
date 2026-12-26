#!/usr/bin/env python3
"""Checks PARTITION_PATH of COPY against DuckDB.

    partition_paths.py BINARY [--seed N] [--rounds N]

Random rows go into directories that a random expression over the columns of PARTITION_BY names. Every directory has to hold the same rows
as in DuckDB, or both have to refuse the statement: a path that is null, empty, absolute or has `..` in it, and one of two partitions.
There are up to 3,000 partitions, which several tasks write. File names aren't compared.
DuckDB has no ORDER_BY for JSON.
"""

import argparse
import collections
import os
import random
import subprocess
import sys
import tempfile

import duckdb

TEXTS = ["'a'", "'b c'", "'x/y'", "'50%'", "'é'", "'A=1'", "''", "'.'", "'..'", "NULL", "'__HIVE_DEFAULT_PARTITION__'"]


def path(rng, keys):
    k = rng.choice(keys)
    return rng.choice([
        lambda: "/".join(["'p'"] + [f"' || {c}::VARCHAR || '" for c in keys]).replace("'p'/'", "'p/", 1).replace("'/'", "/") + "'",
        lambda: f"coalesce({k}::VARCHAR, 'none') || '/' || coalesce({keys[-1]}::VARCHAR, 'none')",
        lambda: "path_join(" + ", ".join(f"hive_partition_component('{c}', {c})" for c in keys) + ")",
        lambda: f"CASE WHEN {k} IS NULL THEN 'nothing/at/all' ELSE 'k_' || {k} END",
        lambda: "concat_ws('-', " + ", ".join(f"coalesce({c}::VARCHAR, 'null')" for c in keys) + ")",
        lambda: k,
        lambda: f"('dir' || {k})",
        lambda: "format('{}/{}', 'x', " + f"coalesce({k}::VARCHAR, 'none'))",
        lambda: f"'./a//' || hash({', '.join(keys)}) || '/'",
        lambda: rng.choice(["'all'", "'/abs/' || coalesce(a::VARCHAR, 'n')", "''"]),
        lambda: "other",
    ])()


def read(root, form):
    """The rows of each directory under `root`."""
    out = {}
    for d, _, files in os.walk(root):
        if not files:
            continue
        rows = collections.Counter()
        for f in files:
            names = os.path.join(d, f).replace("'", "''")
            got = duckdb.connect().execute(f"FROM read_{form}('{names}', hive_partitioning = false{', all_varchar = true' if form == 'csv' else ''})")
            columns = tuple(c[0] for c in got.description)
            rows.update((columns, *map(str, r)) for r in got.fetchall())
        out[os.path.relpath(d, root)] = rows
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--rounds", type=int, default=60)
    a = p.parse_args()
    rng = random.Random(a.seed)
    wrong = refused = 0
    with tempfile.TemporaryDirectory() as top:
        for i in range(a.rounds):
            many = rng.random() < 0.1
            n = rng.choice([20_000, 100_000]) if many else rng.choice([0, 1, 5, 40])
            texts = rng.sample(TEXTS, rng.randint(1, 5))
            source = f"SELECT i AS id, (i * 7) % {rng.choice([1, 40]) if many else 3} AS a, ([{', '.join(texts)}]::VARCHAR[])[1 + i % {len(texts)}] AS b, i % 5 = 0 AS c, i AS other FROM range({n}) t(i)"
            keys = rng.sample(["a", "b", "c"], rng.randint(1, 3))
            form = rng.choice(["parquet", "parquet", "csv", "json"])
            more = "".join(f", {x}" for x in ["WRITE_PARTITION_COLUMNS", "FILE_SIZE_BYTES 1000", "ORDER_BY (id)"] if rng.random() < 0.2 and not (form == "json" and x.startswith("ORDER")))
            get = lambda to: f"COPY ({source}) TO '{to}' (FORMAT {form}, PARTITION_BY ({', '.join(keys)}), PARTITION_PATH {said}{more})"
            said = path(rng, keys)
            ours, theirs = os.path.join(top, f"o{i}"), os.path.join(top, f"d{i}")
            bad = [run(a.binary, get(ours)), None]
            try:
                duckdb.connect().execute(get(theirs))
            except duckdb.Error as e:
                bad[1] = str(e).split("\n")[0]
            if bad[0] and bad[1]:
                refused += 1
                continue
            if bool(bad[0]) != bool(bad[1]) or read(ours, form) != read(theirs, form):
                wrong += 1
                print(f"---- {get('DIR')}\nours: {bad[0] or sorted(read(ours, form))[:8]}\nDuckDB: {bad[1] or sorted(read(theirs, form))[:8]}")
    print(f"{a.rounds} statements from seed {a.seed}, {refused} refused by both, {wrong} wrong")
    return wrong > 0


def run(binary, sql):
    """What is wrong with `sql`, if anything."""
    done = subprocess.run([binary, "--no-init", sql], capture_output=True, text=True, timeout=300)
    return done.stderr.strip() or "failed" if done.returncode else None


if __name__ == "__main__":
    sys.exit(main())
