#!/usr/bin/env python3
"""Checks joins, windows and groupings over partitioned files against DuckDB.

    hive_joins.py BINARY [--seed N] [--rounds N]

Each round writes two folders of Parquet, CSV or JSON files with the keys in `key=value` directories, nulls among them, and a small table.
The keys are what joins, partitions of windows, groups, set operations and subqueries go by, together with columns inside the files, so
that a filter that is passed from one side to the other decides which files are read. Both engines have to give the same rows. DuckDB
2.0.1 has internal errors in some windows over keys, which are counted apart.
"""

import argparse
import collections
import os
import random
import sys
import tempfile
from pathlib import Path

import duckdb

KEYS = {
    "bigint": ["1", "2", "3", "10"],
    "varchar": ["a", "b", "B", "c d", "é"],
    "date": ["2024-01-01", "2024-01-02", "2024-02-01"],
}


def write(rng, con, root, typ, two):
    """A folder with the columns k (and g, if `two`), id, x, s."""
    form = rng.choice(["parquet", "parquet", "parquet", "csv", "json"])
    keys = ", ".join(f"'{v}'" for v in KEYS[typ])
    n = rng.choice([5, 40, 400, 5000])
    con.execute(f"""copy (select case when hash(i, 1) % 11 = 0 then null else ([{keys}])[1 + (hash(i, 2) % {rng.randint(1, len(KEYS[typ]))})::int] end as k,
        (hash(i, 3) % 3)::int as g, i as id, (hash(i, 4) % 20)::int as x, case when hash(i, 5) % 7 = 0 then null else 's' || (hash(i, 6) % 9) end as s
        from range({n}) t(i)) to '{root}' (format {form}, partition_by ({'k, g' if two else 'k'}){'' if rng.random() < 0.7 else ', write_partition_columns true'})""")
    depth = "*/*" if two else "*"
    types = f"{{'k': {typ}{', ' + chr(39) + 'g' + chr(39) + ': int' if two else ''}}}"
    given = ""
    if form != "parquet":
        columns = "'id': 'bigint', 'x': 'int', 's': 'varchar'"
        given = f", {'types' if form == 'csv' else 'columns'} = {{{columns}{'' if two or form == 'csv' else ', ' + chr(39) + 'g' + chr(39) + ': ' + chr(39) + 'int' + chr(39)}}}"
    return f"(select k, g, id, x, s from read_{form}('{root}/{depth}/*.{form}', hive_partitioning = true, hive_types = {types}{given}))"


def query(rng, a, b, typ):
    lit = lambda: f"{typ} '{rng.choice(KEYS[typ])}'"
    test = lambda t: rng.choice([f"{t}.k = {lit()}", f"{t}.k <> {lit()}", f"{t}.k in ({lit()}, {lit()})", f"{t}.k > {lit()}", f"{t}.k is null", f"{t}.k is not null", f"{t}.x < 10", f"{t}.g = 1",
                                 f"{t}.s = 's3'", f"coalesce({t}.k, {lit()}) = {lit()}", f"({t}.k = {lit()} or {t}.x = 4)", f"{t}.k = (select max(k) from b)"])
    where = lambda t: f" where {test(t)}" + (f" and {test(t)}" if rng.random() < 0.4 else "") if rng.random() < 0.7 else ""
    on = rng.choice(["a.k = b.k", "a.k = b.k and a.g = b.g", "a.k = b.k and a.x = b.x", "a.g = b.g and a.x = b.x and a.s = b.s", "a.k is not distinct from b.k and a.x = b.x", "a.k = b.k and a.x < b.x", "a.k = b.k and b.x = 3"])
    kind = rng.choice(["join", "join", "left join", "right join", "full join", "semi join", "anti join"])
    over = lambda: f"(partition by {rng.choice(['k', 'k, g', 'g', 'k, s', 'x % 3', 'k is null'])} order by {rng.choice(['x', 'x desc', 's nulls first', 'id'])}, id{rng.choice(['', ' rows between 2 preceding and current row', ' rows between unbounded preceding and unbounded following'])})"
    call = lambda: rng.choice(["row_number()", "rank()", "sum(x)", "count(s)", "min(k)", "max(s)", "lag(k)", "lead(x, 2)", "first_value(s)", "last_value(k)", "avg(x)", "count(k)", "ntile(3)"])
    shown = "a.k, a.g, a.id" if kind in ("semi join", "anti join") else "a.k, b.k, a.id, b.id"
    total = "count(*), sum(a.id), count(a.k), min(a.k), max(a.k)" if kind in ("semi join", "anti join") else "count(*), sum(a.id), sum(b.x), count(b.k), min(a.k), max(b.k)"
    side = "b" if kind == "right join" else "a"
    return rng.choice([
        lambda: f"select {total} from a {kind} b on {on}{where(side)}",
        lambda: f"select {total} from a {kind} b on {on}{where(side)}",
        lambda: f"select {side}.k, {total} from a {kind} b on {on}{where(side)} group by {side}.k",
        lambda: f"select {total} from a {kind} b on {on} join w on {side}.k = w.k and w.tag = {rng.choice([0, 1])}",
        lambda: f"select k, id, {call()} over {over()}, {call()} over {over()} from a{where('a')}",
        lambda: f"select * from (select k, g, id, x, s, {call()} over {over()} r from a) a{where('a')}",
        lambda: f"select k, id from a{where('a')} qualify row_number() over {over()} <= 2",
        lambda: f"select k, g, count(*), sum(x), count(distinct s), max(k) from a{where('a')} group by {rng.choice(['k, g', 'rollup (k, g)', 'cube (k, g)', 'grouping sets ((k), (g), ())'])}",
        lambda: f"select distinct k, s from a{where('a')}",
        lambda: f"select k, x from a{where('a')} {rng.choice(['union', 'union all', 'except', 'intersect', 'except all', 'intersect all'])} select k, x from b{where('b')}",
        lambda: f"select id from a where k {rng.choice(['in', 'not in'])} (select k from b{where('b')}){' and k is not null' if rng.random() < 0.5 else ''}",
        lambda: f"select id, (select {rng.choice(['count(*)', 'max(b.id)', 'sum(b.x)'])} from b where b.k = a.k and b.x = a.x) from a{where('a')}",
        lambda: f"select id from a where {rng.choice(['exists', 'not exists'])} (select 1 from b where b.k = a.k and b.x > a.x + 5)",
        lambda: f"select k, x, id from a{where('a')} order by k {rng.choice(['', 'desc', 'nulls first'])}, x, id limit {rng.choice([1, 7, 100])} offset {rng.choice([0, 0, 3])}",
        lambda: f"select a.k, w.tag, count(*) from a left join w on a.k = w.k and w.tag > 0{where('a')} group by all",
        lambda: f"select k, arg_max(id, x * 100000 + id), arg_min(s, id), list(id order by id)[1:3]::varchar from a{where('a')} group by k",
    ])()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--rounds", type=int, default=30)
    a = p.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python" / "src"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "logic"))
    import compare
    import engines

    rng = random.Random(a.seed)
    seen = collections.Counter()
    with tempfile.TemporaryDirectory(prefix="iceblood-hive-joins-") as folder:
        Path(folder, "ours").mkdir()
        ours = engines.Iceblood(os.path.abspath(a.binary), Path(folder, "ours"), 1000, 2, 60)
        theirs = duckdb.connect()
        for i in range(a.rounds):
            typ = rng.choice(list(KEYS))
            sides = [write(rng, theirs, f"{folder}/{i}{n}", typ, rng.random() < 0.5) for n in "ab"]
            few = ", ".join(f"({typ} '{v}', {n % 3})" for n, v in enumerate(KEYS[typ]))
            head = f"with a as (from {sides[0]}), b as (from {sides[1]}), w(k, tag) as (values {few}, (null, 0)) "
            for _ in range(25):
                q = head + query(rng, *sides, typ)
                shown = f"select columns(*)::varchar from ({q})"
                try:
                    x = sorted(map(tuple, compare.shown(*ours.run(shown))))
                except engines.Failed as e:
                    x = "ERR " + str(e)[:200]
                try:
                    y = sorted(tuple("NULL" if v is None else v if v != "" else "(empty)" for v in r) for r in theirs.execute(shown).fetchall())
                except duckdb.Error as e:
                    y = "ERR " + str(e).replace("\n", " ")[:300]
                if isinstance(y, str) and ("INTERNAL" in y or "FATAL" in y):
                    seen["DuckDB crashes"] += 1
                    theirs = duckdb.connect()
                    continue
                kind = "both fail" if isinstance(x, str) and isinstance(y, str) else "same" if x == y else "only ours fails" if isinstance(x, str) else "only DuckDB fails" if isinstance(y, str) else "other rows"
                seen[kind] += 1
                if kind == "both fail" and seen[kind] < 3:
                    print(f"both fail: {q[len(head):]}\n  {x}\n  {y}")
                if kind.startswith("o"):
                    if isinstance(x, list) and isinstance(y, list):
                        cx, cy = collections.Counter(x), collections.Counter(y)
                        x, y = f"{len(x)} rows, only here {list((cx - cy).items())[:4]}", f"{len(y)} rows, only here {list((cy - cx).items())[:4]}"
                    print(f"BAD {kind}: {q}\n  ours   {x}\n  DuckDB {y}")
        ours.close()
    bad = sum(n for k, n in seen.items() if k.startswith("o"))
    print(f"seed {a.seed}: {dict(seen)}, {bad} bad")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
