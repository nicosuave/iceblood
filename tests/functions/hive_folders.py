#!/usr/bin/env python3
"""Checks reads of folders partitioned by random values against DuckDB.

    hive_folders.py BINARY [--seed N] [--rounds N]

Files are written into `key=value` directories with values that look like numbers, dates or texts, escaped ones, and nulls. A query
filters, groups or joins by the keys, so files that are left out by their directory would show as missing rows. Both engines have to
give the same types and rows, or fail both.

Three things are ours on purpose and not compared: numbers with leading zeros stay texts, dates and timestamps together are timestamps, and
texts compare with literals of other types that DuckDB wants cast, which counts as stricter.
"""

import argparse
import collections
import os
import random
import sys
import tempfile
import urllib.parse
from pathlib import Path

import duckdb

NULL = "__HIVE_DEFAULT_PARTITION__"
KINDS = {
    "whole": ["1", "2", "10", "-3", "0"],
    "padded": ["01", "1", "007", "10"],
    "large": ["9223372036854775807", "9223372036854775808", "-1", "5"],
    "date": ["2024-01-02", "2024-02-29", "1969-12-31"],
    "stamp": ["2024-01-02 03:04:05", "2024-01-02 00:00:00", "2024-01-02"],
    "text": ["a", "B", "b c", "x/y", "é", "a=b", "50%", "'q'", "A"],
    "double": ["1.5", "2", "1e3", "-0.0"],
    "bool": ["true", "false"],
}
LITERALS = {
    "whole": ["1", "2", "3.5", "'10'", "-3"],
    "padded": ["1", "'01'", "'1'", "7"],
    "large": ["'5'", "'9223372036854775807'", "'-1'"],
    "date": ["DATE '2024-01-02'", "'2024-02-29'", "TIMESTAMP '2024-01-02 01:00:00'"],
    "stamp": ["'2024-01-02 03:04:05'", "TIMESTAMP '2024-01-02'", "DATE '2024-01-02'"],
    "text": ["'a'", "'b c'", "'x/y'", "'é'", "'a=b'", "'50%'", "'B'"],
    "double": ["1.5", "'2'", "2"],
    "bool": ["true", "'false'"],
}
TYPES = {"whole": ["bigint", "varchar", "integer"], "padded": ["varchar", "bigint"], "large": ["varchar"], "date": ["date", "varchar"],
         "stamp": ["timestamp", "varchar"], "text": ["varchar"], "double": ["varchar"], "bool": ["boolean", "varchar"]}


def case(rng, folder, i, writer):
    root = Path(folder, f"d{i}")
    keys = rng.sample(["k", "Year", "p q", "v"], rng.choice([1, 1, 2]))
    kinds = [rng.choice(list(KINDS)) for _ in keys]
    form = rng.choice(["parquet", "parquet", "csv", "json"])
    for f in range(rng.choice([1, 2, 4, 6])):
        parts = [NULL if rng.random() < 0.1 else rng.choice(KINDS[k]) for k in kinds]
        d = root.joinpath(*(f"{k}={urllib.parse.quote(v, safe=' ')}" for k, v in zip(keys, parts)))
        d.mkdir(parents=True, exist_ok=True)
        rows = rng.choice([1, 2, 3])
        # Some files hold a column of the same name as a key, whose value then comes from the directory.
        writer.execute(f"copy (select {f} * 10 + i as id, (i * 7 + {f}) % 3 as v from range({rows}) t(i)) to '{d}/f{f}.{form}' (format {form})")
    options = ["hive_partitioning = true"] if rng.random() < 0.7 else []
    given = [n for n, k in enumerate(kinds) if k in ("padded", "stamp") or rng.random() < 0.2]
    if given:
        options = ["hive_partitioning = true", "hive_types = {" + ", ".join(f"'{keys[n]}': {rng.choice(TYPES[kinds[n]])}" for n in given) + "}"]
    elif options and rng.random() < 0.2:
        options.append("hive_types_autocast = false")
    if rng.random() < 0.2:
        options.append("union_by_name = true")
    n = rng.randrange(len(keys))
    key, lit = f'"{keys[n]}"', lambda: rng.choice(LITERALS[kinds[n]])
    test = lambda: rng.choice([
        f"{key} = {lit()}", f"{key} <> {lit()}", f"{key} < {lit()}", f"{key} >= {lit()}", f"{key} is null", f"{key} is not null",
        f"{key} in ({lit()}, {lit()})", f"{key} not in ({lit()}, {lit()})", f"{key} between {lit()} and {lit()}",
        f"{key} is distinct from {lit()}", f"{key}::varchar like '%1%'", f"length({key}::varchar) > 1", f"coalesce({key}::varchar, 'a') = 'a'",
        f"{key} = (select max({key}) from src)", f"id % 2 = 0"])
    where = rng.choice(["", " where {0}", " where {0}", " where {0} and {1}", " where {0} or {1}", " where not ({0})"]).format(test(), test())
    src = f"read_{form}('{root}/**/*.{form}'{''.join(', ' + o for o in options)})"
    head = f"with src as (from {src}) "
    query = head + rng.choice([
        f"select * from src{where}", f"select * from src{where}", f"select id, {key} from src{where}",
        f"select {key}, count(*), sum(id) from src{where} group by all", f"select count(*) from src{where}",
        f"select min({key}), max({key}), count({key}), count(distinct {key}) from src{where}",
        f"select a.id, b.id from src a join src b on a.{key} = b.{key}", f"select distinct {key} from src{where}"])
    return query, sorted(str(p.relative_to(root)) for p in root.rglob("*.*") if p.is_file())


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--rounds", type=int, default=400)
    a = p.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python" / "src"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "logic"))
    import compare
    import engines

    rng = random.Random(a.seed)
    seen = collections.Counter()
    with tempfile.TemporaryDirectory(prefix="iceblood-hive-folders-") as folder:
        Path(folder, "ours").mkdir()
        ours = engines.Iceblood(os.path.abspath(a.binary), Path(folder, "ours"), 1000, 2, 60)
        theirs = duckdb.connect()
        for i in range(a.rounds):
            query, files = case(rng, folder, i, theirs)
            shown = f"select * from (select columns(*)::varchar from ({query}))"
            kinds = f"select columns(*) from (describe {query})"
            try:
                x = sorted(map(tuple, compare.shown(*ours.run(shown)))), [r[1] for r in compare.shown(*ours.run(kinds))]
            except engines.Failed as e:
                x = "ERR " + str(e)[:200]
            try:
                y = [tuple("NULL" if v is None else v if v != "" else "(empty)" for v in r) for r in theirs.execute(shown).fetchall()]
                y = sorted(y), [r[1] for r in theirs.execute(kinds).fetchall()]
            except duckdb.Error as e:
                y = "ERR " + str(e).replace("\n", " ")[:300]
            if isinstance(x, str) and isinstance(y, str):
                kind = "both fail"
            elif x == y:
                kind = "same"
            elif isinstance(y, str) and ("Cannot compare values" in y or "Could not convert string" in y or "Cannot mix values" in y):
                kind = "stricter"
            else:
                kind = "only ours fails" if isinstance(x, str) else "only DuckDB fails" if isinstance(y, str) else "other rows" if x[0] != y[0] else "other types"
                print(f"BAD {kind}: {query}\n  files  {files}\n  ours   {str(x)[:300]}\n  DuckDB {str(y)[:300]}")
            seen[kind] += 1
        ours.close()
    bad = sum(n for k, n in seen.items() if k not in ("same", "both fail", "stricter"))
    print(f"seed {a.seed}: {dict(seen)}, {bad} bad")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
