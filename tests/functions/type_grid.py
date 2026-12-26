#!/usr/bin/env python3
"""Goes through every pair of operand types for operators, functions, CASE, set operations and joins, against DuckDB.

    type_grid.py BINARY [--seed N] [--part I/N] [--only TEXT] [--refused] [--types]

An operand is a column of one of 26 types, or a literal without a type: a number, a quoted text, NULL. The seed says which columns become
typed constants instead, and which values the rows have. Value and type of the result have to be DuckDB's. Where a query fails for one
engine, it runs again for each row, so that a value that can't be cast doesn't hide the others.

type_pairs.py compares rows with constants inside iceblood, type_edges.py has the values at the ends of the types. --refused prints what only
one engine refuses, --types where only the type differs. Neither fails the run; crashes and other values do, but for
those that `kept` explains.
"""

import argparse
import collections
import os
import random
import re
import struct
import sys
import tempfile
from pathlib import Path

import duckdb

TYPES = {
    "tinyint": ["1", "-3", "100"], "utinyint": ["1", "2", "200"], "smallint": ["1", "2", "-300"], "usmallint": ["1", "2", "60000"], "integer": ["1", "2", "70000"], "uinteger": ["1", "2", "4000000000"],
    "bigint": ["1", "-5", "5000000000"], "ubigint": ["1", "2", "18446744073709551615"], "hugeint": ["1", "2", "-20000000000000000000"], "float": ["1", "1.5", "0.1"], "double": ["1.5", "2", "1e20"],
    "decimal(3,1)": ["1", "1.5", "-20.5"], "decimal(18,4)": ["1.5", "2", "123456.7891"], "boolean": ["true", "false", "true"], "date": ["2024-01-02", "2024-02-29", "1969-12-31"],
    "timestamp": ["2024-01-02", "2024-01-02 03:04:05.678", "1969-12-31 23:59:59"], "timestamp_s": ["2024-01-02", "2024-01-02 03:04:05", "1970-01-01"],
    "timestamp_ns": ["2024-01-02", "2024-01-02 03:04:05.678912345", "1970-01-01"], "timestamptz": ["2024-01-02 00:00:00+00", "2024-01-02 03:04:05+02", "1970-01-01 00:00:00+00"],
    "time": ["03:04:05", "00:00:00", "23:59:59.5"], "varchar": ["1", "1.5", "2024-01-02", "x", "true", "02"], "blob": ["1", "x", "ab"], "uuid": ["00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-00000000000a", "ffffffff-ffff-ffff-ffff-ffffffffffff"],
    "interval": ["1 day", "25 hours", "1 month"], "bit": ["1", "0101", "11"], "integer[]": ["[1, 2]", "[]", "[3]"],
}
LITERALS = ["1", "300", "5000000000", "-1", "1.5", "1.50", "2e0", "'1'", "'1.5'", "'x'", "'2024-01-02'", "'2024-01-02 03:04:05'", "'true'", "null", "true"]
VALUES = """{a} = {b}|{a} <> {b}|{a} < {b}|{a} >= {b}|{a} is distinct from {b}|{a} + {b}|{a} - {b}|{a} * {b}|{a} / {b}|{a} // {b}|{a} % {b}|{a} ** {b}|{a} & {b}|{a} << {b}|{a} >> {b}|{a} || {b}
{a} in ({b}, {b})|{a} not in ({b}, null)|{a} between {b} and {b}|{b} between {a} and 2|{a} = any([{b}])|({a}, 1) = ({b}, 1)|case when r = 0 then {a} else {b} end|case {a} when {b} then 1 else 0 end|if(r = 1, {a}, {b})
coalesce({a}, {b})|ifnull({a}, {b})|nullif({a}, {b})|greatest({a}, {b})|least({a}, {b})|[{a}, {b}]|{{'k': [{a}, {b}]}}|map([{a}], [{b}])|map {{{a}: 1, {b}: 2}}|list_contains([{a}], {b})|list_position([{a}], {b})|list_append([{a}], {b})
list_concat([{a}], [{b}])|list_has_any([{a}], [{b}])|list_intersect([{a}], [{b}])|[{a}] = [{b}]|{{'k': {a}}} < {{'k': {b}}}|case when r = 0 then [{a}] else [{b}] end|add({a}, {b})|subtract({a}, {b})|multiply({a}, {b})|divide({a}, {b})
mod({a}, {b})|fmod({a}, {b})|pow({a}, {b})|xor({a}, {b})|gcd({a}, {b})|lcm({a}, {b})|atan2({a}, {b})|concat({a}, {b})|concat_ws('-', {a}, {b})|round({a}, {b})|{a} like {b}|starts_with({a}, {b})|contains({a}, {b})
date_diff('day', {a}, {b})|date_trunc('hour', {a}) = {b}|age({a}, {b})|lag({a}, 1, {b}) over (order by r)|coalesce(null, {a}, {b}, 1)|sum(case when r = 0 then {a} else {b} end) over ()|max(coalesce({a}, {b})) over ()|bit_and({a}) over () = {b}
arg_max({a}, {b}) over ()|list_reduce([{a}, {b}], lambda x, y: x + y)|list_sum([{a}, {b}])|list_sort([{a}, {b}])|list_sort(list_distinct([{a}, {b}]))|list_transform([{a}], lambda x: x = {b})|list_filter([{a}, {b}], lambda x: x is not null)
nextafter({a}, {b})|time_bucket({a}, {b})|make_date({a}, {b}, 1)|union_value(k := {a}) = {b}|strpos({a}, {b})|left({a}, {b})|lpad({a}, 5, {b})|hamming({a}, {b})|fdiv({a}, {b})|repeat({a}, least({b}, 3))|substr({a}, {b})|{a}[{b}]|[{a}, {a}][{b}]|struct_pack(k := {a}) = struct_pack(k := {b})|row({a}) < row({b})|{a} not between {b} and {a}
lead({a}, 1, {b}) over (order by r)|list_value({a}, {b}, null)|array_slice([{a}, {b}], 1, {b})|list_prepend({a}, [{b}])|map([{b}], [1])[{a}]|element_at(map([{b}], [1]), {a})|max({a}) over () < {b}|sum({a}) over () = {b}
avg({a}) over () + {b}|count({a}) over () + {b}|min_by({a}, {b}) over ()|{a}::varchar || {b}|-{a} = {b}|abs({a}) = {b}|case when {a} < {b} then {a} end|case {a} when {b} then {a} when 1 then {b} end|list_max([{a}, {b}])|list_min([{a}, {b}])
{a} between symmetric {b} and {a}|{a} = all([{b}])|{a} <> all([{b}, null])|date_part('year', {a}) = {b}|date_add({a}, {b})|datediff('hour', {a}, {b})|datesub('month', {a}, {b})
list_reverse([{a}, {b}])|flatten([[{a}], [{b}]])|list_zip([{a}], [{b}])|struct_extract({{'k': {a}}}, 'k') = {b}|{{'k': {a}}}.k = {b}|try_cast({a} as double) = {b}|replace({a}, {b}, 'z')|{a} is not distinct from {b}""".replace("\n", "|").split("|")
# `{t}` stands for the rows. The result is one column `v`.
QUERIES = """select {a} as v from {t} union all select {b} from {t}~select {a} as v from {t} union select {b} from {t}~select {a} as v from {t} except select {b} from {t}~select {a} as v from {t} intersect select {b} from {t}
select x.r * 10 + y.r as v from (select r, {a} as k from {t}) x join (select r, {b} as k from {t}) y on x.k = y.k~select k as v from (select {a} as k from {t}) x full join (select {b} as k from {t}) y using (k)
select x.r * 10 + y.r as v from (select r, {a} as k from {t}) x join (select r, {b} as k from {t}) y on x.k < y.k~select r as v from {t} where {a} in (select {b} from {t})~select r as v from {t} where {a} not in (select {b} from {t})
select r as v from {t} where {a} = {b}~select r as v from {t} where {a} <> {b} or {b} is null~select (select max(k) from (select {b} as k from {t}) u where u.k = {a}) as v from {t}~select v from (select unnest([{a}, {b}]) as v from {t})
select count(*) as v from (select {a} as k from {t}) x anti join (select {b} as k from {t}) y on x.k = y.k~select r as v from {t} order by case when r = 0 then {a} else {b} end, r limit 2~select sum(v) as v from (select {a} as v from {t} union all select {b} from {t})
with recursive q(n, v) as (select r, {a} from {t} union all select n + 10, {b} from q, {t} where n < 5 and n = r) select v from q~select v from (select {a} as v from {t} union all by name select {b} as v from {t})
select first(v order by v) as v from (select coalesce({a}, {b}) as v from {t}) group by v~select r as v from {t} group by r, {a} having min({a}) = min({b})""".replace("\n", "~").split("~")


def operand(rng, t, name):
    """The column or constant for type `t`, and its values in the rows."""
    if t not in TYPES:
        return t, None
    if rng.random() < 0.25:
        return f"'{rng.choice(TYPES[t])}'::{t}", None
    values = [f"'{v}'::{t}" for v in rng.sample(TYPES[t], 3)]
    if rng.random() < 0.2:
        values[2] = f"null::{t}"
    return name, values


def normal(v):
    return "NULL" if v is None else "(empty)" if v == "" else v.replace("-nan", "nan")


def plain(t, v):
    """`v` without the sign of a zero, and a FLOAT without digits that it doesn't have."""
    if t == "FLOAT" and v not in ("NULL", "nan", "inf", "-inf"):
        return repr(struct.unpack("f", struct.pack("f", float(v)))[0] + 0.0)
    return "0.0" if v == "-0.0" else v


def kept(e, s, t, ours, theirs):
    """Why `ours` differs from `theirs` on purpose, or nothing."""
    quoted = s.startswith("'") or t.startswith("'")
    if quoted and ours[0][0] == "DOUBLE" and re.search("INT|BIGNUM", theirs[0][0]):
        return "'1.5' beside a whole number is 1.5, DuckDB rounds it"
    if "1) = (" in e or "row(" in e:
        return "DuckDB compares rows with a text in them as text, but not the text by itself"
    if re.match("greatest|least", e) and ("bit" in (s, t) or "interval" in (s, t)):
        return "DuckDB's GREATEST and LEAST of BIT and INTERVAL contradict its own < and >"
    if e.startswith("date_trunc('hour', {a}) = ") and s == "date":
        return "DuckDB finds no row where the start of the hour of a DATE is that DATE, but does for a single row"


def family(t):
    return "text literal" if t.startswith("'") else "literal" if t not in TYPES else t


class Both:
    def __init__(self, start, compare, engines):
        self.start, self.compare, self.engines = start, compare, engines
        self.ours, self.theirs = start(), duckdb.connect()
        self.theirs.execute("set timezone = 'UTC'")
        self.theirs.execute("set memory_limit = '1GB'")

    def of_ours(self, q):
        try:
            return sorted((r[0].replace('"NULL"', "NULL"), plain(r[0], r[1])) for r in self.compare.shown(*self.ours.run(q)))
        except self.engines.Failed as e:
            return str(e)[:160]
        except (self.engines.Crashed, self.engines.Hung) as e:
            self.ours = self.start()
            return type(e).__name__.upper() + " " + str(e)[:300]

    def of_duck(self, q):
        try:
            return sorted((r[0].replace('"NULL"', "NULL"), plain(r[0], normal(r[1]))) for r in self.theirs.execute(q).fetchall())
        except duckdb.Error as e:
            if "INTERNAL" in str(e) or "FATAL" in str(e):
                self.theirs = duckdb.connect()
                self.theirs.execute("set timezone = 'UTC'")
                self.theirs.execute("set memory_limit = '1GB'")
                return "crash"
            return str(e).replace("\n", " ")[:160]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--part", default="0/1")
    p.add_argument("--only", default="")
    p.add_argument("--refused", action="store_true")
    p.add_argument("--types", action="store_true")
    a = p.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python" / "src"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "logic"))
    import compare
    import engines

    part, parts = map(int, a.part.split("/"))
    rng = random.Random(a.seed)
    kinds = list(TYPES) + LITERALS
    seen = collections.Counter()
    with tempfile.TemporaryDirectory(prefix="iceblood-type-grid-") as folder:

        def start():
            engine = engines.Iceblood(os.path.abspath(a.binary), Path(folder), 1000, 2, 60)
            engine.run("set timezone = 'UTC'")
            return engine

        both = Both(start, compare, engines)
        number = 0
        for s in kinds:
            for t in kinds:
                if s not in TYPES and t not in TYPES:
                    continue
                (x, xs), (y, ys) = operand(rng, s, "a"), operand(rng, t, "b")
                rows = lambda some: "(values " + ", ".join(f"({r}, {(xs or 'nnn')[r].replace('n', 'null') if not xs else xs[r]}, {'null' if not ys else ys[r]})" for r in some) + ") t(r, a, b)"
                for e in VALUES + QUERIES:
                    number += 1
                    if number % parts != part or a.only not in e:
                        continue
                    whole = e in QUERIES
                    make = lambda some: "select typeof(v), v::varchar from (" + (e if whole else "select r, " + e + " as v from {t}").format(a=x, b=y, t=rows(some)) + ")"
                    tries = [[0, 1, 2]]
                    q = make(tries[0])
                    o, d = both.of_ours(q), both.of_duck(q)
                    if not whole and (isinstance(o, str) or isinstance(d, str)) and not (isinstance(d, str) and re.match("Binder|Parser|Catalog", d)):
                        results = [(make([r]), both.of_ours(make([r])), both.of_duck(make([r]))) for r in tries[0]]
                    else:
                        results = [(q, o, d)]
                    for q, o, d in results:
                        if isinstance(o, str) and re.match("CRASHED|HUNG", o):
                            kind = "CRASH"
                        elif d == "crash":
                            kind = "DuckDB crashes"
                        elif isinstance(o, str) or isinstance(d, str):
                            kind = "same" if isinstance(o, str) and isinstance(d, str) else "only ours fails" if isinstance(o, str) else "only DuckDB fails"
                        elif o == d:
                            kind = "same"
                        else:
                            kind = "OTHER TYPE" if sorted(v for _, v in o) == sorted(v for _, v in d) else "OTHER VALUE"
                            if kind == "OTHER TYPE" and all(v == "NULL" for _, v in o):
                                kind = "same"
                            if kind == "OTHER VALUE" and kept(e, s, t, o, d):
                                kind = "kept"
                        seen[kind] += 1
                        if kind in ("OTHER VALUE", "CRASH") or a.types and kind == "OTHER TYPE" or a.refused and kind.startswith("only"):
                            print(f"{kind} | {e} | {family(s)} | {family(t)} | {q} | ours {str(o)[:200]} | DuckDB {str(d)[:200]}")
        both.ours.close()
    print(f"seed {a.seed}: {dict(seen)}")
    return 1 if seen["OTHER VALUE"] or seen["CRASH"] else 0


if __name__ == "__main__":
    sys.exit(main())
