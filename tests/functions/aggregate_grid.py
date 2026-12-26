#!/usr/bin/env python3
"""Every aggregate and window function over every type, in every form, against DuckDB.

    aggregate_grid.py BINARY [groups|frames] [--rows N] [--memory MB] [--workers N] [--seed N] [--part I/N] [--only TEXT] [--type NAME] [--refused] [--types]

`groups` asks for each function over a column of each type: plain, DISTINCT, FILTER, ORDER BY inside, several of these, over all rows, no rows,
few groups, many and nearly one a row. `frames` asks for each over ROWS, RANGE and GROUPS frames with each EXCLUDE. Columns have few values or
many, NULLs, and where the type has them NaN, infinities and -0.0. The table is a Parquet file. With many rows and little memory groups and
partitions go to disk.

Calls run together, which is how they share work, and one by one where the answers differ. Doubles may differ after 9 digits. --refused prints
what only one engine refuses, --types where only the type differs. Neither fails the run; crashes and other values do, but for `kept`.
"""

import argparse
import collections
import os
import random
import re
import sys
import tempfile
from pathlib import Path

import duckdb

REALS = "['nan', 'inf', '-inf', '-0.0', '0', '1.5', '-2.25', '1e10', '3']"
# Name: type, texts of a few values, an expression of the number i for many, and whether a Parquet file keeps the type.
COLUMNS = {
    "tinyint": ("tinyint", "[-128, 127, 0, 1, -1, 5]", "i % 251 - 125", 1), "smallint": ("smallint", "[-32768, 32767, 0, 7]", "i % 60000 - 30000", 1), "integer": ("integer", "[-2147483648, 2147483647, 0, 1, 2, 3]", "i * 7 - 100000", 1),
    "bigint": ("bigint", "[-9223372036854775807, 9223372036854775807, 0, 1, 2]", "i * 90000000011", 1), "utinyint": ("utinyint", "[0, 255, 1, 2]", "i % 256", 1), "usmallint": ("usmallint", "[0, 65535, 1]", "i % 65536", 1), "uinteger": ("uinteger", "[0, 4294967295, 1]", "i * 9", 1),
    "ubigint": ("ubigint", "[0, 18446744073709551615, 9223372036854775808, 1]", "i::hugeint * 5000000000000 + 9223372036854775000", 1), "hugeint": ("hugeint", "['-170141183460469231731687303715884105727', '9223372036854775808', '0', '1', '-1', '99999999999999999999']", "i::hugeint * 1000000000000000000000", 0),
    "uhugeint": ("uhugeint", "['340282366920938463463374607431768211455', '0', '1', '18446744073709551616']", "i::uhugeint * 1000000000000000000000", 0), "bignum": ("bignum", "['12345678901234567890123456789012345678901234567890', '0', '-1', '7']", "i", 0),
    "float": ("float", REALS, "(i % 9001) / 8", 1), "double": ("double", REALS, "i / 4", 1), "tame": ("double", "[0, 0.5, 1, 2, 3.25, -4]", "(i % 10007) / 16 - 300", 1),
    "decimal(4,1)": ("decimal(4,1)", "['999.9', '-999.9', '0', '0.1', '1.5']", "(i % 19000 - 9500) / 10", 1), "decimal(18,3)": ("decimal(18,3)", "['999999999999999.999', '0', '-1.001', '2.5']", "i / 1000", 1),
    "decimal(38,10)": ("decimal(38,10)", "['9999999999999999999999999999.9999999999', '0', '-1.5', '2.0000000001']", "i::decimal(38,10) * 123456789012", 1), "boolean": ("boolean", "['true', 'false']", "i % 2 = 0", 1),
    "varchar": ("varchar", "['', 'a', 'B', 'ab', 'é', 'a longer text than fits', 'a longer text than fits in', '1']", "'text number ' || i", 1), "blob": ("blob", "['', 'x', '\\xFF', 'xy']", "('b' || i)::blob", 1), "bit": ("bit", "['1', '0101', '11', '0000000000001']", "i::integer::bit", 0),
    "date": ("date", "['infinity', '-infinity', '1969-12-31', '2024-02-29', '2024-03-01']", "date '1950-01-01' + i::integer", 1), "time": ("time", "['00:00:00', '23:59:59.999999', '12:00:00']", "time '00:00:00' + interval (i % 86400) second", 1), "timetz": ("timetz", "['12:00:00+00', '13:00:00+01', '00:00:00-05', '23:00:00+02']", "((time '00:00:00' + interval (i % 86400) second)::varchar || '+0' || (i % 3))", 0),
    "timestamp": ("timestamp", "['infinity', '-infinity', '1969-12-31 23:59:59.5', '2024-02-29 01:02:03']", "timestamp '1960-01-01' + interval (i * 977) second", 1), "timestamp_s": ("timestamp_s", "['1969-12-31 23:59:59', '2024-02-29 01:02:03']", "(timestamp '1960-01-01' + interval (i * 977) second)", 0),
    "timestamp_ms": ("timestamp_ms", "['1969-12-31 23:59:59.5', '2024-02-29 01:02:03.123']", "(timestamp '1960-01-01' + interval (i * 977) millisecond)", 0), "timestamp_ns": ("timestamp_ns", "['1969-12-31 23:59:59.500000001', '2024-02-29 01:02:03']", "make_timestamp_ns(i * 1000000007)", 1),
    "timestamptz": ("timestamptz", "['infinity', '2024-02-29 01:02:03+00', '1969-12-31 23:59:59+00']", "timestamptz '2020-01-01 00:00:00+00' + interval (i) hour", 1), "interval": ("interval", "['1 month', '30 days', '1 day', '25 hours', '-1 second', '0 days']", "interval (i) second", 0),
    "uuid": ("uuid", "['00000000-0000-0000-0000-000000000001', 'ffffffff-ffff-ffff-ffff-ffffffffffff', '80000000-0000-0000-0000-000000000000']", "md5(i::varchar)::uuid", 1), "enum": ("enum('x', 'a', 'longer than the rest')", "['x', 'a', 'longer than the rest']", "['x', 'a'][i % 2 + 1]", 0),
    "integer[]": ("integer[]", "['[]', '[1]', '[1, NULL]', '[2, 3]']", "[i, i % 3]", 1), "varchar[]": ("varchar[]", "['[]', '[a]', '[a, NULL]', '[a longer text than fits]']", "['t' || i]", 1), "struct": ("struct(a integer, b varchar)", "[{'a': 1, 'b': 'x'}, {'a': NULL, 'b': 'x'}, {'a': 1, 'b': 'y'}]", "{'a': i % 5, 'b': 'x' || i}", 1),
    "map": ("map(integer, varchar)", "['{1=a}', '{}', '{1=b, 2=c}']", "map([i], ['v' || i])", 0), "json": ("json", "['1', '\"a\"', '{\"a\": 1}', 'null']", "i::varchar", 0), "variant": ("variant", "[1, 2, 3]", "i", 0), "nothing": ("integer", "[NULL]", "NULL", 1),
}
# In calls `x` is the column, `n` a number that is unique, `m` one with NULLs, unique too.
PLAIN = """count(x)|sum(x)|avg(x)|min(x)|max(x)|median(x)|quantile_disc(x, 0.3)|quantile_cont(x, 0.3)|quantile_disc(x, [0.1, 0.5, 1])|quantile_cont(x, [0, 0.25, 0.9])|mad(x)|stddev(x)|stddev_pop(x)|var_samp(x)|var_pop(x)|sem(x)|skewness(x)
kurtosis(x)|kurtosis_pop(x)|entropy(x)|product(x)|fsum(x)|favg(x)|geomean(x)|bit_and(x)|bit_or(x)|bit_xor(x)|bool_and(x)|bool_or(x)|count_if(x)|histogram(x)|sum_no_overflow(x)|bitstring_agg(x)|min(x, 2)|max(x, 3)|list_sort(list(x))
approx_count_distinct(x) > 0|sum(hash(x)::hugeint)""".replace("\n", "|").split("|")
# Their answers depend on the order, so they have one inside. Those of `m` find one row by it.
ORDERED = "first(x ORDER BY n)|last(x ORDER BY n)|any_value(x ORDER BY n)|list(x ORDER BY n)|string_agg(x, '|' ORDER BY n)|list(x ORDER BY x, n)|list(x ORDER BY x DESC NULLS FIRST, n)|first(x ORDER BY x DESC, n)|mode(x ORDER BY n)|array_agg(n ORDER BY x NULLS FIRST, n)".split("|")
BY = """arg_min(x, m)|arg_max(x, m)|arg_max(x, m, 2)|arg_min(x, m, 3)|arg_min_null(x, m)|arg_max_null(x, m)|arg_max_nulls_last(x, n, 2)|arg_min(x, x)|arg_max(x, x)|max(row(x, n))|min(row(x, n))|corr(x, n)|corr(n, x)|covar_pop(x, n)|covar_samp(n, x)
regr_slope(x, n)|regr_slope(n, x)|regr_intercept(x, n)|regr_r2(n, x)|regr_count(x, m)|regr_avgx(x, m)|regr_avgy(x, m)|regr_sxx(n, x)|regr_syy(x, m)|regr_sxy(x, m)|weighted_avg(x, abs(n))|count(*)|count(x) + sum(n)""".replace("\n", "|").split("|")
DISTINCT = [re.sub(r"\(x", "(DISTINCT x", c, count=1) for c in PLAIN if not re.match("list_sort|approx|sum.hash", c)] + ["list(DISTINCT x ORDER BY x)", "list(DISTINCT x ORDER BY x DESC NULLS LAST)", "string_agg(DISTINCT x, ',' ORDER BY x)", "list_sort(list(DISTINCT x))", "count(DISTINCT (x, n % 2))", "first(DISTINCT x ORDER BY x)"]
WINDOWS = "lag(x)|lead(x, 2)|lag(x, 2, x)|lag(x IGNORE NULLS)|first_value(x)|last_value(x)|nth_value(x, 2)|first_value(x IGNORE NULLS)|last_value(x IGNORE NULLS)|nth_value(x, 2 IGNORE NULLS)".split("|")
RANKS = "row_number()|rank()|dense_rank()|percent_rank()|cume_dist()|ntile(3)".split("|")
BOUNDS = [("UNBOUNDED PRECEDING", "CURRENT ROW"), ("UNBOUNDED PRECEDING", "UNBOUNDED FOLLOWING"), ("CURRENT ROW", "UNBOUNDED FOLLOWING"), ("2 PRECEDING", "1 FOLLOWING"), ("1 FOLLOWING", "3 FOLLOWING"), ("4 PRECEDING", "2 PRECEDING"), ("CURRENT ROW", "CURRENT ROW"), ("20 PRECEDING", "20 FOLLOWING"), ("UNBOUNDED PRECEDING", "1 PRECEDING"), ("m0 PRECEDING", "g FOLLOWING"), ("3 FOLLOWING", "1 PRECEDING")]
EXCLUDES = ["", " EXCLUDE CURRENT ROW", " EXCLUDE GROUP", " EXCLUDE TIES"]
# iceblood has no negative zero.
ZERO = re.compile(r"(?<![\w.])-0\.0(?![\d])")
NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:e[+-]?\d+)?", re.I)


def close(a, b, loose=False):
    """Whether two texts are the same but for the last digits of doubles, more of them for moments of far values, which cancel out."""
    share, least = (1e-6, 1e-4) if loose else (1e-9, 1e-15)
    if a == b:
        return True
    if NUMBER.sub("#", a) != NUMBER.sub("#", b):
        return False
    for x, y in zip(NUMBER.findall(a), NUMBER.findall(b)):
        if x != y and ("." not in x + y and "e" not in (x + y).lower() or abs(float(x) - float(y)) > max(share * max(abs(float(x)), abs(float(y))), least)):
            return False
    return True


# Values so far apart, or infinite, that a sum of them loses all digits.
WIDE = ("integer", "uinteger", "bigint", "ubigint", "hugeint", "uhugeint", "bignum", "float", "double", "decimal(18,3)", "decimal(38,10)")


def kept(call, t, ours, theirs):
    """Why the answers differ on purpose, or nothing."""
    name = re.match(r"\w+", call)[0]
    if t == "interval" and name in ("min", "max", "mode", "sum", "arg_min", "arg_max", "arg_max_nulls_last", "quantile_disc", "median", "list_sort", "string_agg", "list", "histogram", "first"):
        return "a month and 30 days are equal, and either stands for both"
    if t == "interval" and name == "avg":
        return "DuckDB divides months, days and time apart and drops what is left of the microseconds"
    if t == "interval" and name == "entropy":
        return "over a window DuckDB counts a month and 30 days apart, unlike in a group"
    if t == "timetz" and re.match("quantile|median|histogram", name):
        return "over a window DuckDB sorts TIMETZ in another order than anywhere else"
    if t in WIDE and re.match("corr|covar|regr|kurt|skew|std|var|sem|avg|favg|fsum|product", name):
        return "nothing is left of sums that cancel out but rounding, and infinity comes and goes with the order"
    if t == "timestamp_ns" and name == "quantile_cont":
        return "DuckDB drops the nanoseconds"
    if t in ("date", "timestamp", "timestamptz") and name == "mad":
        return "infinity is no distance from -infinity"
    if t in ("date", "timestamp", "timestamptz") and name in ("quantile_cont", "median"):
        return "DuckDB rounds what lies between far moments to a double"
    if t == "float" and name in ("quantile_cont", "median", "mad"):
        return "between infinity and itself DuckDB has NaN in 32 bits, and infinity in 64"
    if t == "decimal(18,3)" and name in ("mad", "quantile_cont", "median"):
        return "DuckDB takes what lies between two decimals through a double, even where they are equal"
    if name == "product" and "nan" in str(ours) + str(theirs):
        return "infinity times 0 depends on the order"
    if name == "bitstring_agg":
        return "without a range it is that of the groups left, and in DuckDB that of the file's statistics"
    if t == "bit" and name in ("quantile_disc", "median", "histogram"):
        return "DuckDB sorts BIT by its padding here, unlike in ORDER BY"
    if t in ("float", "double") and name in ("string_agg", "histogram"):
        return "there is no negative zero"
    if name == "sum_no_overflow":
        return "DuckDB's overflows"
    if t == "enum" and ("row(x" in call or name in ("list_sort", "list")):
        return "an ENUM inside a list or struct is text"
    return None


class Both:
    def __init__(self, start, compare, engines):
        self.start, self.compare, self.engines, self.ours, self.theirs = start, compare, engines, start(), self.duck()

    def duck(self):
        con = duckdb.connect()
        con.execute("set timezone = 'UTC'")
        con.execute("set threads = 2")
        con.execute("set memory_limit = '2GB'")
        return con

    def of_ours(self, q):
        try:
            return sorted(self.compare.shown(*self.ours.run(q)))
        except self.engines.Failed as e:
            return str(e)[:200]
        except (self.engines.Crashed, self.engines.Hung) as e:
            self.ours = self.start()
            return type(e).__name__.upper() + " " + str(e)[:300]

    def of_duck(self, q):
        try:
            return sorted(tuple("NULL" if v is None else "(empty)" if v == "" else ZERO.sub("0.0", v.replace("-nan", "nan")) for v in r) for r in self.theirs.execute(q).fetchall())
        except duckdb.Error as e:
            if "INTERNAL" in str(e) or "FATAL" in str(e):
                self.theirs = self.duck()
                return "DUCKDB CRASHED"
            return str(e).replace("\n", " ")[:200]


def same(ours, theirs, loose=False):
    """Whether rows of (key, type, value, type, value, ..) agree, and whether only types don't."""
    if len(ours) != len(theirs):
        return "OTHER VALUE"
    typed = True
    for r, s in zip(ours, theirs):
        if r[0] != s[0] or not all(close(a, b, loose) for a, b in zip(r[2::2], s[2::2])):
            return "OTHER VALUE"
        typed = typed and all(a == b for a, b in zip(r[1::2], s[1::2]))
    return "same" if typed else "OTHER TYPE"


def make(path, rows, seed):
    con = duckdb.connect()
    con.execute("set timezone = 'UTC'")
    items = []
    for i, (name, (t, few, many, stays)) in enumerate(COLUMNS.items()):
        kind = t if stays else "varchar"
        items.append(f"case when hash(i, {seed}, {i}) % 7 = 0 then null else ({few})[(hash(i, {seed}, {i}, 1) % len({few}))::bigint + 1] end::{t}::{kind} as few{i}")
        items.append(f"case when hash(i, {seed}, {i}, 2) % 11 = 0 then null else ({many}) end::{t}::{kind} as many{i}")
    con.execute(f"""copy (select n, m, g0, g4, g1000, gu, o, p, m0, g, {", ".join(items)} from (select (hash(k, {seed}) % 1000003)::bigint as i, k,
        k * 7 % 1000003 as n, case when hash(k, {seed}, 'm') % 5 > 0 then (k * 13 % 1000003) end as m, 0 as g0, hash(k, 'a') % 4 as g4, hash(k, 'b') % 1000 as g1000, case when k % 9 = 0 then k - 1 else k end as gu,
        (hash(k, 'o') % greatest({rows} // 20, 12))::integer as o, hash(k, 'p') % 3 = 0 as p, (hash(k, 'q') % 4)::integer as m0, (hash(k, 'r') % 3)::integer as g from range({rows}) r(k)) order by hash(k)) to '{path}' (row_group_size {max(rows // 6, 100)})""")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("binary")
    p.add_argument("what", nargs="?", default="groups")
    p.add_argument("--rows", type=int, default=150)
    p.add_argument("--memory", type=int, default=1000)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--part", default="0/1")
    p.add_argument("--only", default="")
    p.add_argument("--type", default="")
    p.add_argument("--refused", action="store_true")
    p.add_argument("--types", action="store_true")
    a = p.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "logic"))
    import compare
    import engines

    part, parts = map(int, a.part.split("/"))
    rng = random.Random(a.seed)
    seen = collections.Counter()
    refused = set()
    with tempfile.TemporaryDirectory(prefix="iceblood-aggregate-grid-") as folder:
        path = f"{folder}/t.parquet"
        make(path, a.rows, a.seed)

        def start():
            engine = engines.Iceblood(os.path.abspath(a.binary), Path(folder) / "tables", a.memory, a.workers, 120)
            engine.run("set timezone = 'UTC'")
            return engine

        both = Both(start, compare, engines)

        def rows_of(i, width):
            t, _, _, stays = list(COLUMNS.values())[i]
            return f"(select {width}{i}{'' if stays else '::' + t} as x, n, m, g0, g4, g1000, gu, o, p, m0, g from '{path}')"

        def ask(name, calls, write, form):
            """Compares `calls` in one query that `write` makes of a list of them, and in parts where they differ."""
            calls = [c for c in calls if (name, c, form) not in refused and a.only in c]
            # Up to millions of bits for each group.
            if ("many" in write([]) or a.what == "frames") and name in ("smallint", "usmallint", "integer", "uinteger", "double"):
                calls = [c for c in calls if not c.startswith("bitstring")]
            if not calls:
                return
            q = write(calls)
            o, d = both.of_ours(q), both.of_duck(q)
            failed = isinstance(o, str) or isinstance(d, str)
            loose = len(calls) == 1 and re.match("corr|covar|regr|kurt|skew|std|var|sem|entropy", calls[0]) is not None
            verdict = None if failed else same(o, d, loose)
            if verdict == "same" or len(calls) == 1:
                kind = verdict
                if isinstance(o, str) and re.match("CRASHED|HUNG", o):
                    kind = "CRASH"
                elif d == "DUCKDB CRASHED":
                    kind = "DuckDB crashes"
                elif failed:
                    kind = "both fail" if isinstance(o, str) and isinstance(d, str) else "only ours fails" if isinstance(o, str) else "only DuckDB fails"
                    refused.add((name, calls[0], form))
                elif verdict != "same" and kept(calls[0], name, o, d):
                    kind = "kept"
                seen[kind] += len(calls)
                if kind in ("CRASH", "OTHER VALUE") or a.types and kind == "OTHER TYPE" or a.refused and kind.startswith("only"):
                    if not failed and len(o) == len(d):
                        at = [k for k in range(len(o)) if same([o[k]], [d[k]], loose) != "same"]
                        o, d = [o[k] for k in at[:3]], [d[k] for k in at[:3]]
                    print(f"{kind} | {calls[0].replace('|', '!')} | {name} | {form} | {q.replace(path, 'T')} | ours {str(o)[:260]} | DuckDB {str(d)[:260]}", flush=True)
                return
            half = len(calls) // 2
            for some in (calls[:half], calls[half:]):
                ask(name, some, write, form)

        number = 0
        for i, name in enumerate(COLUMNS):
            for width in ("few", "many"):
                number += 1
                if number % parts != part or a.type and a.type != name:
                    continue
                if a.what == "groups":
                    keys = ["", "empty", "g4", "g1000", "gu", "x"]
                    for key in keys:
                        for form in ("", " FILTER (WHERE p)", " FILTER (WHERE n < 0)"):
                            def write(calls):
                                items = ", ".join(f"{c}{form if not c.startswith('list_sort') and ')' == c[-1] and 'sum(n)' not in c else ''} as c{k}" for k, c in enumerate(calls))
                                by = {"": "", "empty": " where n < 0"}.get(key, f" group by {key}")
                                # Of many groups those of some rows are looked at, which only the finished groups tell.
                                if key in ("g1000", "gu", "x") and a.rows > 2000:
                                    by += f" having max(n) % {max(a.rows // 2000, 1) if key == 'gu' else 7} = 0"
                                shown = ", ".join(f"typeof(c{k}), c{k}::varchar" for k in range(len(calls)))
                                return f"select k::varchar, {shown} from (select {'0' if key in ('', 'empty') else key} as k, {items} from {rows_of(i, width)}{by})"
                            ask(name, PLAIN + ORDERED + BY + DISTINCT, write, form)
                else:
                    frames = [(u, b, e) for u in ("ROWS", "RANGE", "GROUPS") for b in BOUNDS for e in EXCLUDES]
                    for unit, (lo, hi), exclude in random.Random(f"{a.seed} {number}").sample(frames, len(frames) if a.rows <= 200 else 10):
                        order = rng.choice(["o", "o DESC"]) if unit != "ROWS" else rng.choice(["o, n", "o DESC NULLS FIRST, n DESC"])
                        partition = rng.choice(["", "PARTITION BY g4 ", "PARTITION BY g4 "]) if a.rows > 200 or rng.random() < .8 else "PARTITION BY gu "
                        if a.rows > 10000:
                            # DuckDB goes through each frame of many rows anew.
                            partition = f"PARTITION BY {rng.choice(['g1000', 'gu'])} "
                        form = f"({partition}ORDER BY {order} {unit} BETWEEN {lo} AND {hi}{exclude})"

                        def write(calls):
                            items = ", ".join(f"{c} OVER w as c{k}" for k, c in enumerate(calls))
                            shown = ", ".join(f"typeof(c{k}), c{k}::varchar" for k in range(len(calls)))
                            return f"select n::varchar, {shown} from (select n, {items} from {rows_of(i, width)} window w as {form})" + (f" where n % {max(a.rows // 300, 1)} = 0" if a.rows > 200 else "")
                        inside = [c for c in ORDERED + PLAIN + BY + DISTINCT if not c.startswith(("list_sort", "approx", "count(x) + ", "sum(hash"))]
                        # A frame that ends before it starts is an error for any call, which says nothing of the calls.
                        o, d = both.of_ours(write(["count(*)"])), both.of_duck(write(["count(*)"]))
                        if isinstance(o, str) and isinstance(d, str):
                            seen["frames that both refuse"] += 1
                            continue
                        # Rows that tie in the order have no first one.
                        ask(name, inside + (WINDOWS + RANKS if unit == "ROWS" else ["rank()", "dense_rank()", "percent_rank()", "cume_dist()"]), write, "")
        both.ours.close()
    print(f"{a.what} seed {a.seed}: {dict(seen)}")
    return 1 if seen["OTHER VALUE"] or seen["CRASH"] else 0


if __name__ == "__main__":
    sys.exit(main())
