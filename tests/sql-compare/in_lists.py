#!/usr/bin/env python3
"""Checks IN lists whose members have several types against DuckDB.

    in_lists.py BINARY [--seed N] [--rounds N]

A column of numbers, dates or texts, or a quoted text, is looked up in random lists of literals, typed values, quoted texts, nulls and another column, in
the output and in WHERE. All of them are compared in the type that they have in common, which decides about rounding.
"""

import argparse
import collections
import os
import random
import sys
import tempfile
from pathlib import Path

import duckdb

DAYS = ["'2024-01-02'", "'2024-01-02 00:00:00'", "'2024-01-02 03:04:05'", "'2024-01-03'", "null"]
COLUMNS = [
    ("varchar", ["'1'", "'1.50'", "'10'", "'2'", "'-3'", "'01'", "'1e1'", "null"], False),
    ("varchar", DAYS, True),
    ("integer", ["1", "2", "10", "-3", "null"], False),
    ("utinyint", ["1", "2", "255"], False),
    ("decimal(5,2)", ["1.5", "2", "10", "-3", "null"], False),
    ("double", ["1.5", "2", "10", "null"], False),
    ("date", ["'2024-01-02'", "'2024-01-03'", "null"], True),
    ("timestamp", ["'2024-01-02'", "'2024-01-02 03:04:05'", "null"], True),
]
NUMBERS = ["1", "2", "1.5", "10", "1.50", "-3", "1::bigint", "2::tinyint", "1.5::double", "10::hugeint", "2::decimal(3,1)", "1.5::float", "'1.5'", "'2'", "null", "1::utinyint", "255", "0.001", "1e1"]
MOMENTS = ["date '2024-01-02'", "timestamp '2024-01-02'", "timestamp '2024-01-02 03:04:05'", "'2024-01-03'", "'2024-01-02'", "null", "'2024-01-02 03:04:05'::timestamp_s", "'2024-01-02 03:04:05'::timestamp_ns"]


def query(rng):
    typ, values, moments = rng.choice(COLUMNS)
    items = [rng.choice(MOMENTS if moments else NUMBERS) for _ in range(rng.choice([1, 2, 2, 3, 4]))]
    y = "1"
    if rng.random() < 0.2:
        y, items[0] = items[0], "y"
    left = rng.choice(["'1.5'", "'2'", "'2024-01-02'", "'2024-01-02 03:04:05'"][2 * moments :][:2]) if rng.random() < 0.15 else "x"
    if left != "x":
        # Of texts alone and numbers DuckDB makes the type of the numbers, so '1.5' IN ('2', 255) is true.
        items = [i for i in items if not i.startswith("'") or "::" in i] or ["null"]
    rows = ", ".join(f"({v}::{typ})" for v in rng.sample(values, rng.randint(2, len(values))))
    test = f"{left} {rng.choice(['in', 'not in'])} ({', '.join(items)})"
    src = f"(select x, {y} as y from (values {rows}) t(x))"
    return f"select x::varchar from {src} where {test}" if rng.random() < 0.3 else f"select x::varchar, ({test})::varchar from {src}"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--rounds", type=int, default=2000)
    a = p.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python" / "src"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "logic"))
    import compare
    import engines

    rng = random.Random(a.seed)
    seen = collections.Counter()
    with tempfile.TemporaryDirectory(prefix="iceblood-in-lists-") as folder:
        ours = engines.Iceblood(os.path.abspath(a.binary), Path(folder), 1000, 2, 60)
        theirs = duckdb.connect()
        for _ in range(a.rounds):
            q = query(rng)
            try:
                x = sorted(map(tuple, compare.shown(*ours.run(q))))
            except engines.Failed as e:
                x = "ERR " + str(e)[:200]
            try:
                y = sorted(tuple("NULL" if v is None else v for v in r) for r in theirs.execute(q).fetchall())
            except duckdb.Error as e:
                y = "ERR " + str(e).replace("\n", " ")[:200]
            kind = "both fail" if isinstance(x, str) and isinstance(y, str) else "same" if x == y else "only ours fails" if isinstance(x, str) else "only DuckDB fails" if isinstance(y, str) else "other rows"
            seen[kind] += 1
            if kind.startswith("o"):
                print(f"BAD {kind}: {q}\n  ours   {x}\n  DuckDB {y}")
        ours.close()
    bad = seen["only ours fails"] + seen["other rows"]
    print(f"seed {a.seed}: {dict(seen)}, {bad} bad")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
