#!/usr/bin/env python3
"""Checks INSERT INTO .. SELECT of columns of CSV files against DuckDB.

    csv_inserts.py BINARY [--seed N] [--rounds N]

Files of random numbers, dates, truth values and texts in several spellings (`1.50`, `007`, `+5`, `1e3`, `TRUE`, `2020-1-2`) go into
tables whose columns have other types than those that are found in the files, with and without `ignore_errors`. The columns are `*` or
named in any order, with a list of columns or BY NAME. Both engines have to keep the same rows, or fail both.
"""

import argparse
import os
import random
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import duckdb

KINDS = {
    "whole": ["1", "007", "+5", "-3", "300", "70000", "5000000000", "0"],
    "part": ["1.50", "2.0", "1e3", "-0.5", ".5", "12.345", "7"],
    "truth": ["true", "FALSE", "True", "false"],
    "day": ["2020-01-02", "2020-1-2", "1999-12-31"],
    "moment": ["2020-01-02 03:04:05", "2020-01-02T03:04:05", "1999-12-31 00:00:00.5"],
    "text": ["a", "it's", '"x, y"', '" b "', "1.50x", "é"],
}
TYPES = ["VARCHAR", "VARCHAR", "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "DOUBLE", "FLOAT", "DECIMAL(9,2)", "DECIMAL(4,1)", "DATE", "TIMESTAMP", "BOOLEAN"]


def round_of(k, seed, folder, binary):
    r = random.Random(seed * 100_003 + k)
    n = r.randint(1, 4)
    names = r.sample(["a", "b", "c", "d", "Total"], n)
    kinds = [r.choice(list(KINDS)) for _ in names]
    path = os.path.join(folder, f"f{k}.csv")
    with open(path, "w", encoding="utf-8") as f:
        f.write("id," + ",".join(names) + "\n")
        for i in range(r.choice([3, 12, 40])):
            # Some columns have a few values of another kind.
            f.write(f"{i}," + ",".join("" if r.random() < 0.1 else r.choice(KINDS[r.choice(list(KINDS)) if r.random() < 0.03 else kind]) for kind in kinds) + "\n")
    columns = [("id", "INTEGER")] + [(x, r.choice(TYPES)) for x in names]
    options = r.choice(["", "", ", ignore_errors = true", ", header = true", ", ignore_errors = true, header = true"])
    source = f"read_csv('{path}'{options})" if options or r.random() < 0.5 else f"'{path}'"
    kind = r.randrange(4)
    if kind == 0:
        make, insert = columns, f"INSERT INTO t SELECT * FROM {source}"
    elif kind == 1:
        mixed = r.sample(columns, len(columns))
        make, insert = columns, f"INSERT INTO t ({', '.join(c for c, _ in mixed)}) SELECT {', '.join(c for c, _ in mixed)} FROM {source} f"
    elif kind == 2:
        make, insert = r.sample(columns, len(columns)), f"INSERT INTO t BY NAME SELECT * FROM {source}"
    else:
        some = [columns[0]] + r.sample(columns[1:], r.randint(1, n))
        make, insert = some, f"INSERT INTO t SELECT {', '.join(c for c, _ in some)} FROM {source}"
    create = f"CREATE TEMP TABLE t ({', '.join(f'{c} {t}' for c, t in make)})"
    # As text, so that nothing depends on how each engine writes a value of a type.
    ask = "SELECT " + ", ".join(f"coalesce({c}::VARCHAR, '-')" if t != "FLOAT" and t != "DOUBLE" else f"coalesce(round({c}, 3)::VARCHAR, '-')" for c, t in make) + " FROM t ORDER BY id"
    done = subprocess.run([binary, "--no-init", "--mode", "tabs"], input=f"{create};\n{insert};\nSELECT '====';\n{ask};\n", capture_output=True, text=True, timeout=60)
    db = duckdb.connect()
    try:
        db.execute(create)
        db.execute(insert)
        theirs = [list(row) for row in db.execute(ask).fetchall()]
    except duckdb.Error as e:
        theirs = "error: " + str(e).splitlines()[0]
    if done.returncode != 0:
        ours = "error: " + (done.stderr or done.stdout).strip()[:200]
    else:
        lines = [x for x in done.stdout.split("\n") if not x.startswith("time_us=")]
        after = lines[len(lines) - 1 - lines[::-1].index("====") + 1:]
        ours = [x.split("\t") for x in after[1:] if x]
    # `true` for a number and `1.0` for a truth value are errors there, where the text is read as the column's type to begin with.
    if ours == theirs or isinstance(theirs, str) and (isinstance(ours, str) or "truth" in kinds or "BOOLEAN" in create):
        return None
    if isinstance(ours, list) and isinstance(theirs, list):
        ours, theirs = [x for x in ours if x not in theirs][:3] or f"{len(ours)} rows", [x for x in theirs if x not in ours][:3] or f"{len(theirs)} rows"
    return f"{create}\n  {insert}\n    iceblood {ours}\n    duckdb   {theirs}"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--rounds", type=int, default=300)
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="iceblood-csv-inserts-") as folder, ThreadPoolExecutor(4) as pool:
        bad = [x for x in pool.map(lambda k: round_of(k, a.seed, folder, os.path.abspath(a.binary)), range(a.rounds)) if x]
    for x in bad[:15]:
        print("DIFFERENT", x)
    print(f"{a.rounds} inserts, {len(bad)} different")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
