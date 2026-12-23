"""compare.py BINARY [-v] [TYPE ...]: every type of DuckDB through iceblood and DuckDB, by kind of use.

Prints a table: for each type and kind of use how many of its cases answer alike, types of results and errors included. With -v
the cases that don't, with both answers. Exits with 1 when a case that known.txt doesn't list differs, or any crashes, and --write lists them."""
import collections, itertools, json, pathlib, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

args = [a for a in sys.argv[1:] if not a.startswith("-")]
flags = {a for a in sys.argv[1:] if a.startswith("-")}
BINARY, ONLY = args[0], {a.upper() for a in args[1:]}
KNOWN = pathlib.Path(__file__).parent / "known.txt"

# Values as they are written in text: ordinary ones, both ends, and what is just past them.
WHOLE = {name: (0 if name.startswith("U") else -(2 ** (bits - 1)), 2 ** bits - 1 if name.startswith("U") else 2 ** (bits - 1) - 1)
         for name, bits in (("TINYINT", 8), ("SMALLINT", 16), ("INTEGER", 32), ("BIGINT", 64), ("HUGEINT", 128),
                            ("UTINYINT", 8), ("USMALLINT", 16), ("UINTEGER", 32), ("UBIGINT", 64), ("UHUGEINT", 128))}
VALUES = {name: ["1", "7", str(high), str(low), "0"] + (["-3"] if low else ["200"]) for name, (low, high) in WHOLE.items()}
PAST = {name: [str(high + 1), str(low - 1), "1.5", "2.5", "x", "", " 4 ", "1e2"] for name, (low, high) in WHOLE.items()}
VALUES |= {
    "FLOAT": ["1", "0.1", "-2.5", "3.4e38", "1e-40", "nan", "inf", "16777217"],
    "DOUBLE": ["1", "0.1", "-2.5", "1.7e308", "1e-300", "nan", "-inf", "9007199254740993"],
    "DECIMAL(4,1)": ["1", "0.1", "-2.5", "999.9", "-999.9"],
    "DECIMAL(18,3)": ["1", "0.125", "-2.5", "999999999999999.999"],
    "DECIMAL(38,10)": ["1", "0.1", "-2.5", "9999999999999999999999999999.9999999999"],
    "BOOLEAN": ["true", "false"],
    "VARCHAR": ["1", "a", "", "true", "2020-01-02"],
    "BLOB": ["a", "\\x00\\xFF", ""],
    "BIT": ["1", "0101", "11111111"],
    "DATE": ["2020-01-02", "1969-12-31", "0001-01-01", "9999-12-31"],
    "TIME": ["10:20:30.123456", "00:00:00", "23:59:59.999999"],
    "TIME_NS": ["10:20:30.123456789", "00:00:00", "23:59:59.999999999"],
    "TIMETZ": ["10:20:30.123456+02", "00:00:00+00", "12:00:00-05:30", "10:20:30+15:59"],
    "TIMESTAMP": ["2020-01-02 10:20:30.123456", "1969-12-31 23:59:59.5", "2020-01-01"],
    "TIMESTAMP_S": ["2020-01-02 10:20:30.6", "1969-12-31 23:59:59", "2020-01-01"],
    "TIMESTAMP_MS": ["2020-01-02 10:20:30.1236", "1969-12-31 23:59:59.5", "2020-01-01"],
    "TIMESTAMP_NS": ["2020-01-02 10:20:30.123456789", "1969-12-31 23:59:59.5", "2020-01-01"],
    "TIMESTAMPTZ": ["2020-01-02 10:20:30.123456+02", "1969-12-31 23:59:59.5+00", "2020-01-01"],
    "INTERVAL": ["1 day", "2 months 3 days 04:05:06.7", "-1 year", "30 days"],
    "UUID": ["a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11", "00000000-0000-0000-0000-000000000000"],
    "ENUM('b','a')": ["a", "b"],
    "BIGNUM": ["1", "-7", "340282366920938463463374607431768211456"],
    "INTEGER[]": ["[1, 2]", "[]", "[NULL]"],
    "INTEGER[2]": ["[1, 2]", "[3, NULL]"],
    "STRUCT(a INTEGER, b VARCHAR)": ["{'a': 1, 'b': x}"],
    "MAP(VARCHAR, INTEGER)": ["{a=1, b=2}"],
}
PAST |= {
    "FLOAT": ["1e39", "x", ""], "DOUBLE": ["1e309", "x"], "DECIMAL(4,1)": ["1000", "0.05", "0.15", "x"], "BOOLEAN": ["2", "t", "no"],
    "DATE": ["2020-02-30", "2020-1-2", "infinity", "x"], "TIME": ["24:00:00", "25:00:00", "1:2:3", "10:20"], "TIMETZ": ["10:20:30", "10:20:30+16:00", "10:20:30+16"],
    "TIME_NS": ["10:20:30.1", "x"], "TIMESTAMP_S": ["x"], "TIMESTAMP_MS": ["infinity"], "UUID": ["x", "{a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11}"], "ENUM('b','a')": ["c"], "BIGNUM": ["1.5", "x"],
}
NUMBERS = list(WHOLE) + ["FLOAT", "DOUBLE", "DECIMAL(4,1)", "DECIMAL(18,3)", "DECIMAL(38,10)"]
TIMES = ["DATE", "TIME", "TIME_NS", "TIMETZ", "TIMESTAMP", "TIMESTAMP_S", "TIMESTAMP_MS", "TIMESTAMP_NS", "TIMESTAMPTZ", "INTERVAL"]
ALIASES = {"INT1": "TINYINT", "INT2": "SMALLINT", "SHORT": "SMALLINT", "INT16": "SMALLINT", "INT4": "INTEGER", "INT": "INTEGER", "SIGNED": "INTEGER", "INT32": "INTEGER", "INTEGRAL": "INTEGER", "INT8": "BIGINT",
           "LONG": "BIGINT", "INT64": "BIGINT", "OID": "BIGINT", "INT128": "HUGEINT", "UINT8": "UTINYINT", "UINT16": "USMALLINT", "UINT32": "UINTEGER", "UINT64": "UBIGINT", "UINT128": "UHUGEINT", "FLOAT4": "FLOAT",
           "REAL": "FLOAT", "FLOAT8": "DOUBLE", "FLOAT(20)": "FLOAT", "FLOAT(30)": "DOUBLE", "NUMERIC": "DECIMAL(18,3)", "DEC(4,1)": "DECIMAL(4,1)", "BOOL": "BOOLEAN", "LOGICAL": "BOOLEAN", "TEXT": "VARCHAR", "STRING": "VARCHAR",
           "BPCHAR": "VARCHAR", "CHAR": "VARCHAR", "NVARCHAR": "VARCHAR", "VARCHAR(3)": "VARCHAR", "BYTEA": "BLOB", "BINARY": "BLOB", "VARBINARY": "BLOB", "BITSTRING": "BIT", "TIMESTAMP_US": "TIMESTAMP", "DATETIME": "TIMESTAMP",
           "TIMESTAMP WITH TIME ZONE": "TIMESTAMPTZ", "TIME WITH TIME ZONE": "TIMETZ", "GUID": "UUID", "VARINT": "BIGNUM"}


def q(s):
    return "'" + s.replace("'", "''") + "'"


def lit(t, v):
    return f"{q(v)}::{t}"


def cases():
    """Pairs of (type, kind of use) and a query."""
    for t, vs in VALUES.items():
        a, b = lit(t, vs[0]), lit(t, vs[1] if len(vs) > 1 else vs[0])
        rows = f"(values {', '.join(f'({i}, {lit(t, v)})' for i, v in enumerate(vs))}, (98, {lit(t, vs[0])}), (99, null)) v(i, x)"
        for v in vs + PAST.get(t, []):
            yield t, "text", f"select {lit(t, v)}::varchar, typeof({lit(t, v)})"
            yield t, "text", f"select x::{t}::varchar, try_cast(x as {t})::varchar from (values ({q(v)})) v(x)"
        for alias, of in ALIASES.items():
            if of == t: yield t, "text", f"select typeof({q(vs[0])}::{alias})"
        for u in VALUES:
            if u == t: continue
            yield t, "casts", f"select typeof(x::{u}), x::{u}::varchar from {rows} where i = 0"
            yield t, "casts", f"select i, try_cast(x as {u})::varchar from {rows} order by i"
            yield t, "together", f"select typeof(coalesce({a}, {lit(u, VALUES[u][0])}))"
            yield t, "together", f"select typeof(x) from (select {a} x union all select {lit(u, VALUES[u][0])}) limit 1"
            yield t, "compared", f"select {a} = {lit(u, VALUES[u][0])}, {a} < {lit(u, VALUES[u][0])}"
        numeric, timely = t in NUMBERS + ["BIGNUM"], t in TIMES
        if numeric or timely:
            for u in NUMBERS if numeric else TIMES + ["INTEGER"]:
                for op in ["+", "-", "*", "/", "//", "%"] if numeric else ["+", "-"]:
                    e = f"{a} {op} {lit(u, VALUES[u][0])}"
                    yield t, "arithmetic", f"select typeof({e}), ({e})::varchar"
            for v, w in itertools.product(vs, repeat=2) if numeric else []:
                for op in "+-*":
                    yield t, "arithmetic", f"select (x {op} y)::varchar from (values ({lit(t, v)}, {lit(t, w)})) v(x, y)"
            for e in ["x + 1", "1 - x", "x * 2", "x / 2", "x // 2", "x % 2", "x * 1.5", "-x", "x + 1000", "+x", "x * 2.5e0"] if numeric else []:
                yield t, "arithmetic", f"select typeof({e}), ({e})::varchar from (select {b} x)"
        for op in ["=", "<", "<=", "<>", "is distinct from"]:
            yield t, "compared", f"select i, x {op} {b} from {rows} order by i"
        yield t, "compared", f"select i, x = {q(vs[0])}, x in ({q(vs[0])}, {q(vs[-1])}) from {rows} order by i"
        yield t, "compared", f"select x between {a} and {b}, greatest({a}, {b})::varchar, least({a}, {b})::varchar, nullif(x, {a}) is null from {rows} where i = 1"
        yield t, "compared", f"select case when i > 0 then x end is null, typeof(case when i > 0 then x end) from {rows} order by i"
        for more in [f"({q(vs[-1])})", f"(0), ({a})", f"(null), ({q(vs[0])}), (300)"]:
            yield t, "together", f"select typeof(x), x::varchar from (values ({a}), {more}) v(x)"
        for order in ["x", "x desc", "x nulls first", "x desc nulls first"]:
            yield t, "sorted", f"select i, x::varchar from {rows} order by {order}, i"
        yield t, "sorted", f"select i, row_number() over (order by x, i), lag(x) over (order by x, i)::varchar from {rows} order by i"
        yield t, "grouped", f"select x::varchar, count(*) from {rows} group by x order by x"
        yield t, "grouped", f"select distinct x from {rows} order by x"
        yield t, "grouped", f"select count(distinct x), min(x)::varchar, max(x)::varchar, typeof(min(x)) from {rows}"
        yield t, "grouped", f"select x::varchar from {rows} intersect select {a}::varchar"
        yield t, "joined", f"select a.i, b.i from {rows.replace('v(i', 'a(i')} join {rows.replace('v(i', 'b(i')} on a.x = b.x order by all"
        yield t, "joined", f"select a.i, b.i from {rows.replace('v(i', 'a(i')} left join {rows.replace('v(i', 'b(i')} on a.x < b.x order by all"
        yield t, "joined", f"select i from {rows} where x in (select {b}) order by i"
        for f in ["sum", "avg", "bit_and", "bit_or", "bit_xor", "product", "median", "stddev_pop", "first", "any_value", "mode", "count", "string_agg", "favg", "fsum", "quantile_disc", "bool_or", "arg_max"]:
            more = ", 0.5" if f == "quantile_disc" else ", i" if f == "arg_max" else ""
            yield t, "aggregates", f"select typeof({f}(x{more})), {f}(x{more})::varchar from {rows} where i < 2"
        yield t, "aggregates", f"select sum(x)::varchar from {rows} where i > 1 and i < 4"
        for f in ["hash", "abs", "sign", "ceil", "floor", "round", "even", "sqrt", "to_json", "hex", "bin", "bit_count", "@", "isnan", "year", "epoch", "hour", "length", "upper", "md5", "factorial", "to_hex", "chr", "ln", "json_quote",
                  "timezone", "timezone_hour", "date_trunc_day", "last_day", "strftime", "format", "printf", "round1", "gcd", "lcm", "pow", "shl", "shr", "and", "or", "xor", "not", "concat", "list", "struct", "dayname", "trunc", "nanosecond", "epoch_ns", "datesub"]:
            call = {"date_trunc_day": "date_trunc('day', {x})", "strftime": "strftime({x}, '%Y %H %n')", "format": "format('{{}}', {x})", "printf": "printf('%d', {x})", "round1": "round({x}, 1)", "gcd": "gcd({x}, {x})", "lcm": "lcm({x}, {x})",
                    "pow": "pow({x}, 2)", "shl": "{x} << 2", "shr": "{x} >> 1", "and": "{x} & {x}", "or": "{x} | {x}", "not": "~{x}", "xor": "xor({x}, {x})", "concat": "'a' || {x}", "list": "[{x}, null]", "struct": "{{'k': {x}}}",
                    "datesub": "date_diff('hour', {x}, {x})", "@": "@{x}"}.get(f, f + "({x})").format(x="x")
            yield t, "functions", f"select typeof({call}), ({call})::varchar from {rows} where i < 2 order by i"
        yield t, "functions", f"select i, hash(x) from {rows} order by i"
        for made in ["x::JSON", "[x]::JSON", "to_json({'k': x})", "json_array(x, x)", "json_object('k', x)", "coalesce(null::JSON, x)", "json_group_array(x)"]:
            yield t, "json", f"select ({made})::varchar from {rows} where i = 1"
        yield t, "json", f"select {a}::JSON::varchar, [{b}]::JSON::varchar"
        yield t, "json", f"select i, typeof(x::JSON::{t}), x::JSON::{t}::varchar, [x]::JSON::{t}[]::varchar from {rows} where i < 2 order by i"
        for s in [vs[-1], "300", "-1", "1.5", "nope", "NULL", ""]:
            yield t, "read", f"select {q('[' + s + ']')}::{t}[]::varchar"
            yield t, "read", f"select {q('{a: ' + s + '}')}::STRUCT(a {t})::varchar"
            yield t, "read", f"select x::{t}[]::varchar from (values ({q('[' + s + ', null]')})) v(x)"
            yield t, "read", f"select try_cast({q('[' + s + ', null]')} as {t}[])::varchar"
            for j in [s, '"' + s + '"']:
                yield t, "read", f"select {q(j)}::JSON::{t}::varchar"
                yield t, "read", f"select {q('[' + j + ']')}::JSON::{t}[]::varchar"
                yield t, "read", f"select from_json({q('[' + j + ']')}, {q(json.dumps([t]))})::varchar"
        yield t, "answers", f"select {a} x"
        yield t, "answers", f"select x from {rows} order by i"
        yield t, "answers", f"select [{a}, {b}], {{'k': {a}}}, map {{'k': {b}}}"


con = duckdb.connect()
con.execute("set threads = 1; set timezone = 'UTC'")


def shown(v):
    return "NULL" if v is None else str(v)


def theirs(sql):
    try:
        # As text, so that Python's own types don't matter.
        cols = len(con.execute(sql).description)
        names = [f"c{i}" for i in range(cols)]
        rows = con.execute(f"select {', '.join(f'coalesce({n}::varchar, chr(0))' for n in names)} from ({sql}) t({', '.join(names)})").fetchall()
        return [tuple("NULL" if v == "\0" else v for v in r) for r in rows]
    except duckdb.Error as e:
        return "error: " + str(e).split("\n")[0]


def ours(sql):
    p = subprocess.run([BINARY, "--folder", "/nonexistent", sql], capture_output=True, text=True, timeout=60)
    if p.returncode < 0 or "blood crash" in p.stderr or "panic" in p.stderr: return ["crash: " + p.stderr[:200]]
    if p.returncode: return "error: " + p.stderr.strip().replace("iceblood: ", "")
    import csv, io
    # An empty line is one empty text.
    return [tuple(r) or ("",) for r in csv.reader(io.StringIO(p.stdout))][1:]


def main():
    todo = [c for c in cases() if not ONLY or any(c[0].startswith(o) for o in ONLY)]
    with ThreadPoolExecutor(4) as pool: mine = list(pool.map(lambda c: ours(c[2]), todo))
    good, all_, bad = collections.Counter(), collections.Counter(), []
    for (t, kind, sql), a in zip(todo, mine):
        b = theirs(sql)
        same = a == b or isinstance(a, str) and isinstance(b, str)
        all_[t, kind] += 1
        good[t, kind] += same
        if not same: bad.append((t, kind, sql, a, b))
    kinds = list(dict.fromkeys(k for _, k in all_))
    print("| type | " + " | ".join(kinds) + " |\n|---|" + "---|" * len(kinds))
    for t in dict.fromkeys(t for t, _ in all_):
        print(f"| {t} | " + " | ".join(f"{good[t, k]}/{all_[t, k]}" for k in kinds) + " |")
    print(f"{sum(good.values())} of {sum(all_.values())} cases alike")
    if "-v" in flags:
        for t, kind, sql, a, b in bad: print(f"{t}, {kind}: {sql}\n    ours   {str(a)[:300]}\n    duckdb {str(b)[:300]}")
    if "--write" in flags: KNOWN.write_text("".join(f"{sql}\n" for *_, sql, _, _ in bad))
    known = set(KNOWN.read_text().splitlines()) if KNOWN.exists() else set()
    new = [b for b in bad if b[2] not in known or "crash" in str(b[3])]
    if new: print(f"{len(new)} of these aren't in known.txt")
    sys.exit(bool(new))


main()
