#!/usr/bin/env python3
"""Checks COPY FROM CSV files into tables of given types against DuckDB.

    csv_copies.py BINARY [--seed N] [--rounds N]

The types of the table decide what a value is, and whether the first row is a header, so files have a header with the names of the
table, one with other names, or none, few rows, nulls, quotes and values that don't fit. Types include those that read_csv never finds:
UUID, INTERVAL, ENUM, BLOB, unsigned integers, lists and structs. Both engines have to keep the same rows, or fail both. DuckDB takes a
first row with a UUID without dashes for a header and drops it, which is counted apart.
"""

import argparse
import collections
import os
import random
import sys
import tempfile
from pathlib import Path

import duckdb

VALUES = {
    "integer": ["1", "-7", "007", "+5", "1.5", "2147483648", "1e3", "x", " 4"],
    "bigint": ["1", "9223372036854775807", "9223372036854775808", "1_000", "z"],
    "utinyint": ["0", "255", "256", "-1", "3.4"],
    "double": ["1.5", "-0.25", "1e300", "inf", "NaN", "a", "5"],
    "decimal(6,2)": ["1.5", "1.555", "9999.99", "10000", "-3", "q"],
    "boolean": ["true", "f", "1", "0", "TRUE", "yes", "no", "maybe"],
    "date": ["2020-01-02", "2020-1-2", "01/02/2020", "2020-13-01", "20200102", "epoch"],
    "timestamp": ["2020-01-02 03:04:05", "2020-01-02", "2020-01-02T03:04:05.678Z", "2020-01-02 25:00:00", "noon"],
    "time": ["03:04:05", "03:04", "24:00:00", "3:4:5.6", "late"],
    "uuid": ["00000000-0000-0000-0000-00000000000a", "0000000000000000000000000000000B", "{00000000-0000-0000-0000-00000000000c}", "nope"],
    "interval": ["1 day", "02:00:00", "3 months 4 days", "soon"],
    "enum('a', 'b c')": ["a", "b c", "A", "d"],
    "blob": ["abc", "\\x41b", "é"],
    "varchar": ["abc", "", "a,b", 'say "hi"', "two\nlines", "é", " pad ", "NULL", "12"],
    "integer[]": ["[1, 2]", "[]", "[1, NULL]", "[x]", "1"],
    "struct(k integer, v varchar)": ["{'k': 1, 'v': a}", "{k: 2, v: 'b'}", "{'k': 3}", "oops"],
}
BARE = "0000000000000000000000000000000B"
NAMES = ["id", "name", "at", "value", "Total", "x y", "note"]


def quoted(text, always):
    return '"' + text.replace('"', '""') + '"' if always or any(c in text for c in ',"\n;|') else text


def case(rng, folder, i):
    types = [rng.choice(list(VALUES)) for _ in range(rng.choice([1, 1, 2, 3, 4]))]
    names = rng.sample(NAMES, len(types))
    # Most files are clean, as one bad value hides everything else.
    clean = rng.random() < 0.75
    rows = []
    for _ in range(rng.choice([0, 1, 2, 3, 8])):
        row = []
        for t in types:
            good = [v for v in VALUES[t] if v not in ("x", "z", "a", "q", "maybe", "noon", "late", "nope", "soon", "oops", "[x]", "d", "A") or t in ("enum('a', 'b c')", "varchar") and v == "a"]
            row.append(None if rng.random() < 0.12 else rng.choice(good[:2] if clean else VALUES[t]))
        rows.append(row)
    head = rng.choice(["own", "own", "other", "none", "upper"])
    first = {"own": [names], "other": [[f"col_{c}" for c in "pqrs"[: len(types)]]], "none": [], "upper": [[n.upper() for n in names]]}[head]
    delim = rng.choice([",", ",", ";", "|"])
    always = rng.random() < 0.2
    lines = [delim.join("" if v is None else quoted(v, always) for v in row) for row in first + rows]
    path = f"{folder}/f{i}.csv"
    Path(path).write_text("".join(x + "\n" for x in lines), newline="")
    options = []
    if rng.random() < 0.25:
        options.append("header" if head != "none" else "header false")
    if rng.random() < 0.3:
        options.append(f"delimiter '{delim}'")
    if rng.random() < 0.15:
        options.append("ignore_errors true")
    if rng.random() < 0.1:
        options.append("null_padding true")
    if rng.random() < 0.1:
        options.append("nullstr 'NULL'")
    columns = ", ".join(f'"{n}" {t}' for n, t in zip(names, types))
    copy = f"copy t{i} from '{path}'" + (f" ({', '.join(options)})" if options else "")
    show = "select " + ", ".join(f"coalesce(\"{n}\"::varchar, '<null>')" for n in names) + f" from t{i}"
    return f"create table t{i} ({columns})", copy, show, "\n".join(lines)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--rounds", type=int, default=300)
    a = p.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python" / "src"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "logic"))
    import compare
    import engines

    rng = random.Random(a.seed)
    seen = collections.Counter()
    with tempfile.TemporaryDirectory(prefix="iceblood-csv-copies-") as folder:
        Path(folder, "ours").mkdir()
        ours = engines.Iceblood(os.path.abspath(a.binary), Path(folder, "ours"), 1000, 2, 60)
        theirs = duckdb.connect()

        def of_ours(make, copy, show):
            ours.run(make)
            try:
                ours.run(copy)
            except engines.Failed as e:
                return "ERR " + str(e)[:200]
            return sorted(map(tuple, compare.shown(*ours.run(show))))

        def of_duck(make, copy, show):
            theirs.execute(make)
            try:
                theirs.execute(copy)
            except duckdb.Error as e:
                return "ERR " + str(e).replace("\n", " ")[:300]
            return sorted(tuple(v if v != "" else "(empty)" for v in r) for r in theirs.execute(show).fetchall())

        for i in range(a.rounds):
            make, copy, show, text = case(rng, folder, i)
            x, y = of_ours(make, copy, show), of_duck(make, copy, show)
            if isinstance(x, str) and isinstance(y, str):
                seen["both fail"] += 1
            elif x == y:
                seen["same"] += 1
            elif BARE in text.split("\n")[0] and not isinstance(x, str) and not isinstance(y, str) and len(x) == len(y) + 1:
                seen["known"] += 1
            else:
                kind = "only ours fails" if isinstance(x, str) else "only DuckDB fails" if isinstance(y, str) else "other rows"
                seen[kind] += 1
                print(f"BAD {kind}: {make}; {copy}\n  file   {text[:300]!r}\n  ours   {str(x)[:300]}\n  DuckDB {str(y)[:300]}")
        ours.close()
    bad = sum(n for k, n in seen.items() if k not in ("same", "both fail", "known"))
    print(f"seed {a.seed}: {dict(seen)}, {bad} bad")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
