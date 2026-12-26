#!/usr/bin/env python3
"""Checks what values of different types become when they meet, against DuckDB.

    mixed_types.py BINARY [--seed N] [--rounds N]

CASE, COALESCE, GREATEST, NULLIF, BETWEEN, comparisons, joins, set operations, VALUES, lists and list functions over two or three
operands of random types, each a literal, a typed constant or a column. The type of the result and its rows have to be the same.
Queries that one engine refuses are counted, and shown with --refused.

Left out, as we differ on purpose: a quoted fraction beside a whole number in arithmetic, `1::BIGINT + '1.5'`, which DuckDB rounds; and
decimals that need more than 38 digits together, where DuckDB drops digits after the point. The type of nothing but nulls isn't compared.
Other types of the same rows, such as a DECIMAL with room for more digits, are printed and don't fail the run.
"""

import argparse
import collections
import os
import random
import sys
import tempfile
from pathlib import Path

import duckdb

TYPES = {
    "tinyint": ["1", "-3", "100"], "utinyint": ["1", "200"], "smallint": ["1", "-300"], "integer": ["1", "2", "70000"], "uinteger": ["1", "4000000000"],
    "bigint": ["1", "-5", "5000000000"], "ubigint": ["1", "18446744073709551615"], "hugeint": ["1", "170141183460469231731687303715884105727"],
    "float": ["1", "1.5", "0.1"], "double": ["1", "1.5", "0.1", "1e20"], "decimal(3,1)": ["1", "1.5", "-20.5"], "decimal(18,4)": ["1.5", "0.1", "123456.7891"],
    "decimal(20,2)": ["1", "1.5"], "boolean": ["true", "false"],
    "date": ["2024-01-02", "1969-12-31"], "timestamp": ["2024-01-02", "2024-01-02 03:04:05.678"], "timestamp_s": ["2024-01-02 03:04:05"], "timestamp_ms": ["2024-01-02 03:04:05.678"],
    "timestamp_ns": ["2024-01-02 03:04:05.678912345", "2024-01-02"], "timestamptz": ["2024-01-02 00:00:00+00"], "time": ["03:04:05", "00:00:00"],
    "varchar": ["1", "1.5", "2024-01-02", "x", "true", ""], "blob": ["1", "x"], "uuid": ["00000000-0000-0000-0000-000000000001"], "interval": ["1 day", "24 hours", "1 month"],
}
NUMBERS = list(TYPES)[:13]
MOMENTS = ["date", "timestamp", "timestamp_s", "timestamp_ms", "timestamp_ns", "timestamptz"]
LITERALS = ["1", "2", "1.5", "0.1", "100", "1e1", "'1'", "'1.5'", "'2024-01-02'", "'x'", "null", "true", "300", "5000000000", "-1", "1.50"]


def operands(rng, n):
    """Expressions for `n` operands, and the FROM clause that has their columns."""
    pool = rng.choice([NUMBERS, NUMBERS, MOMENTS, NUMBERS + ["varchar", "boolean"], MOMENTS + ["varchar", "time"], list(TYPES)])
    out, columns = [], []
    for i in range(n):
        if rng.random() < 0.3:
            out.append(rng.choice(LITERALS))
            continue
        t = rng.choice(pool)
        if rng.random() < 0.3:
            out.append(f"'{rng.choice(TYPES[t])}'::{t}")
        else:
            columns.append((f"c{i}", t))
            out.append(f"c{i}")
    rows = []
    for r in range(3):
        rows.append("(" + ", ".join([str(r)] + ["null" if rng.random() < 0.15 else f"'{rng.choice(TYPES[t])}'::{t}" for _, t in columns]) + ")")
    names = ", ".join(["r"] + [c for c, _ in columns])
    return out, f"(values {', '.join(rows)}) t({names})"


def query(rng):
    (a, b, c), t = operands(rng, 3)
    op = rng.choice(["=", "<>", "<", ">=", "is distinct from", "is not distinct from"])
    e = rng.choice([
        f"case when r = 0 then {a} when r = 1 then {b} else {c} end", f"case when r = 0 then {a} else {b} end", f"case {a} when {b} then 'b' when {c} then 'c' else '-' end",
        f"coalesce({a}, {b})", f"coalesce({a}, {b}, {c})", f"ifnull({a}, {b})", f"nullif({a}, {b})", f"greatest({a}, {b})", f"least({a}, {b}, {c})", f"if(r > 0, {a}, {b})",
        f"{a} {op} {b}", f"{a} {op} {b}", f"{a} between {b} and {c}", f"[{a}, {b}]", f"[{a}, {b}, {c}]", f"[{a}, {b}] {rng.choice(['=', '<', '<>'])} [{c}, {b}]",
        f"list_contains([{a}, {b}], {c})", f"list_position([{a}, {b}], {c})", f"{c} = any([{a}, {b}])", f"{c} in [{a}, {b}]", f"list_append([{a}], {b})", f"list_concat([{a}], [{b}])",
        f"map {{{a}: 1, {b}: 2}}", f"map {{1: {a}, 2: {b}}}", f"{{'k': {a}}} = {{'k': {b}}}", f"row({a}, 1) < row({b}, 2)", f"case when r = 0 then [{a}] else [{b}] end",
        f"case when r = 0 then {{'k': {a}}} else {{'k': {b}}} end", f"{a} {rng.choice(['+', '-', '*', '/', '//', '%'])} {b}".replace("'1.5' ", "'2' ") if b != "'1.5'" else f"{a} // {b}", f"list_has_any([{a}], [{b}, {c}])", f"list_intersect([{a}, {b}], [{c}])",
        f"lag({a}, 1, {b}) over (order by r)", f"struct_pack(k := {a}, l := {b})", f"list_value({a}, {b})::varchar", f"range({a}, {b})", f"{a} not in ({b}, {c})", f"{a} in ({b}, {c})", f"power({a}, {b})", f"round({a}, 1)", f"concat({a}, {b})", f"{a} || {b}",
    ])
    if rng.random() < 0.75:
        return f"select r, {e} as v from {t}"
    return rng.choice([
        f"select {a} as v from {t} {rng.choice(['union', 'union all', 'except', 'intersect'])} select {b} from {t}",
        f"select count(*), min(x.r) from (select r, {a} as k from {t}) x {rng.choice(['join', 'left join', 'anti join', 'full join'])} (select r, {b} as k from {t}) y on x.k {rng.choice(['=', '=', '=', '<', 'is not distinct from'])} y.k",
        f"select count(*) from (select {a} as k from {t}) x join (select {b} as k from {t}) y using (k)",
        f"select k as v from (select {a} as k from {t}) x full join (select {b} as k from {t}) y using (k)",
        f"select v from (select unnest([{a}, {b}]) as v from {t})",
        f"select r from {t} where {a} in (select {b} from {t})",
        f"select * from (values ({a}), ({b})) z(v)" if not (a + b).count("c") else f"select {a} as v from {t} union all select {b} from {t} union all select {c} from {t}",
        f"select sum(case when r = 0 then {a} else {b} end) as v from {t}", f"select max(v) as v, count(distinct v) from (select {a} as v from {t} union all select {b} from {t})",
        f"select v, count(*) from (select coalesce({a}, {b}) as v from {t}) group by v",
    ])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--rounds", type=int, default=3000)
    p.add_argument("--refused", action="store_true")
    a = p.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python" / "src"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "logic"))
    import compare
    import engines

    rng = random.Random(a.seed)
    seen = collections.Counter()
    with tempfile.TemporaryDirectory(prefix="iceblood-mixed-types-") as folder:
        ours = engines.Iceblood(os.path.abspath(a.binary), Path(folder), 1000, 2, 60)
        theirs = duckdb.connect()
        ours.run("set timezone = 'UTC'")
        theirs.execute("set timezone = 'UTC'")
        theirs.execute("set memory_limit = '1GB'")
        for _ in range(a.rounds):
            q = query(rng)
            shown = f"select columns(*)::varchar from ({q})"
            kinds = f"select column_type from (describe {q})"
            try:
                x = [r[0] for r in compare.shown(*ours.run(kinds))], sorted(map(tuple, compare.shown(*ours.run(shown))))
            except engines.Failed as e:
                x = "ERR " + str(e)[:200]
            try:
                y = [r[0] for r in theirs.execute(kinds).fetchall()], sorted(tuple("NULL" if v is None else v.replace("-nan", "nan") if v != "" else "(empty)" for v in r) for r in theirs.execute(shown).fetchall())
            except duckdb.Error as e:
                y = "ERR " + str(e).replace("\n", " ")[:200]
            if not isinstance(x, str) and not isinstance(y, str) and x[1] == y[1] and all(r[-1] == "NULL" for r in x[1]):
                y = x
            kind = "both fail" if isinstance(x, str) and isinstance(y, str) else "same" if x == y else "only ours fails" if isinstance(x, str) else "only DuckDB fails" if isinstance(y, str) else "OTHER ROWS" if x[1] != y[1] else "OTHER TYPE"
            seen[kind] += 1
            if kind.startswith("O") or a.refused and kind.startswith("only"):
                print(f"BAD {kind}: {q}\n  ours   {x}\n  DuckDB {y}")
        ours.close()
    bad = seen["OTHER ROWS"]
    print(f"seed {a.seed}: {dict(seen)}, {bad} bad")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
