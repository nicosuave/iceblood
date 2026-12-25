"""Random aggregates over columns of every type, with DISTINCT, FILTER and ORDER BY, over groups, grouping sets and
frames, against DuckDB.

    python aggregate_types.py BIN SEED N [--refused]

Prints the queries whose answers differ and, with --refused, those that only iceblood refuses.
"""
import json, math, os, random, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

iceblood, seed, many = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(seed)
place = tempfile.mkdtemp()
con = duckdb.connect()
con.execute("SET timezone = 'UTC'")

ROWS = 3000
# Name, type, and an expression of the row number `i` and a hash `h` of it.
COLUMNS = [
    ("i8", "TINYINT", "(h % 200 - 100)"), ("i16", "SMALLINT", "(h % 60000 - 30000)"), ("i32", "INTEGER", "(h % 7 - 3)"), ("i64", "BIGINT", "(h % 1000003) * 9000000011"),
    ("u8", "UTINYINT", "(h % 256)"), ("u32", "UINTEGER", "(h % 4294967295)"), ("u64", "UBIGINT", "(h % 5 + 18446744073709551000::UBIGINT)"), ("huge", "DECIMAL(38, 0)", "(h % 11)::HUGEINT * 10000000000000000000000000"),
    ("d1", "DECIMAL(4, 1)", "(h % 300 - 150) / 10"), ("d2", "DECIMAL(18, 3)", "(h % 100000) / 1000"), ("d3", "DECIMAL(38, 10)", "(h % 1000)::DECIMAL(38, 10) * 1234567890123"),
    ("f", "FLOAT", "(h % 1000) / 8"), ("d", "DOUBLE", "(h % 100) / 4"), ("nans", "DOUBLE", "CASE h % 9 WHEN 0 THEN 'nan'::DOUBLE WHEN 1 THEN 'inf'::DOUBLE WHEN 2 THEN '-inf'::DOUBLE WHEN 3 THEN -0.0 ELSE h % 5 END"),
    ("b", "BOOLEAN", "h % 3 = 0"), ("s", "VARCHAR", "['', 'a', 'B', 'ab', 'é', 'zebra', 'a longer text than fits', 'a longer text than fits in'][h % 8 + 1]"), ("bl", "BLOB", "('x' || (h % 6))::BLOB"),
    ("dt", "DATE", "DATE '1960-01-01' + (h % 30000)::INTEGER"), ("far", "DATE", "CASE h % 50 WHEN 0 THEN 'infinity'::DATE ELSE DATE '2000-01-01' + (h % 9)::INTEGER END"), ("tm", "TIME", "TIME '00:00:00' + INTERVAL (h % 86400) SECOND"),
    ("ts", "TIMESTAMP", "TIMESTAMP '1969-12-01' + INTERVAL (h % 10000000) SECOND"), ("tz", "TIMESTAMPTZ", "TIMESTAMPTZ '2020-01-01 00:00:00+00' + INTERVAL (h % 100) HOUR"), ("ns", "TIMESTAMP_NS", "make_timestamp_ns((h % 1000) * 1000000007)"),
    ("u", "UUID", "('00000000-0000-0000-0000-00000000000' || (h % 9))::UUID"), ("l", "INTEGER[]", "CASE h % 4 WHEN 0 THEN [] WHEN 1 THEN [h % 3, NULL] ELSE [h % 3] END"), ("st", "STRUCT(a INTEGER, b VARCHAR)", "{'a': h % 3, 'b': 'x' || (h % 2)}"),
]
# Types that files don't keep, from the columns that they have.
MADE = [("i32::BIT", "BIT"), ("(tm::VARCHAR || '+0' || (i % 3))::TIMETZ", "TIMETZ"), ("INTERVAL (i32) DAY + INTERVAL (i8) MINUTE", "INTERVAL"), ("i32::UHUGEINT", "UHUGEINT"), ("huge::HUGEINT", "HUGEINT"), ("s::VARIANT", "VARIANT"),
        ("tm::TIME_NS", "TIME_NS"), ("ts::TIMESTAMP_S", "TIMESTAMP_S"), ("ts::TIMESTAMP_MS", "TIMESTAMP_MS"), ("NULL", "NULL"), ("(CASE WHEN b THEN 'x' ELSE 'y' END)::ENUM('x', 'y')", "ENUM"), ("MAP([i32], [s])", "MAP")]
NUMBERS = [c for c in COLUMNS if re.match(r"(U?(TINY|SMALL|BIG|HUGE)?INT|DEC|FLO|DOU)", c[1]) and c[0] not in ("nans",)]

con.execute(f"CREATE TABLE t AS SELECT i, " + ", ".join(
    f"CASE WHEN hash(i, '{n}') % 10 = 0 THEN NULL ELSE ({e.replace('h ', f'''(hash(i, '{n}', 1) % 1000000007)::BIGINT ''')})::{t} END AS {n}" for n, t, e in COLUMNS) + f" FROM range({ROWS}) r(i)")
path = f"{place}/t.parquet"
con.execute(f"COPY t TO '{path}' (ROW_GROUP_SIZE 1000)")


def any_column():
    if rnd.random() < 0.2: return rnd.choice(MADE)[0]
    return rnd.choice(COLUMNS)[0]


def number(): return rnd.choice(NUMBERS)[0]


def order(): return ", ".join(f"{rnd.choice(COLUMNS)[0]}{rnd.choice(['', ' DESC', ' NULLS FIRST', ' DESC NULLS LAST'])}" for _ in range(rnd.randint(0, 2)))


def key(): return rnd.choice(["i % 3", "b", "i32", "s", "d1 > 0", "i % 100", "far", "u", "l", "st", "i // 1000", "dt < DATE '1990-01-01'", "tz", "i32::BIT", "nans"])


def aggregate(window=False):
    """An aggregate whose answer doesn't depend on the order of rows, as text."""
    x, y = any_column(), number()
    # DuckDB's quantiles of TIMETZ over frames aren't those of the same rows as a group.
    if window and "TIMETZ" in x: x = "tm"
    distinct = "DISTINCT " if rnd.random() < 0.3 else ""
    tail = f" FILTER (WHERE {rnd.choice(['i32 > 0', 'b', 'i % 7 = 0', 'd < 5', 's IS NULL', 'false'])})" if rnd.random() < 0.3 else ""
    if window:
        frame = rnd.choice(["", "", f"ROWS BETWEEN {rnd.randint(0, 9)} PRECEDING AND {rnd.choice(['CURRENT ROW', '3 FOLLOWING', 'UNBOUNDED FOLLOWING'])}", "ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING"])
        tail += f" OVER ({rnd.choice(['', 'PARTITION BY i % 5 ', 'PARTITION BY b '])}ORDER BY i {frame})"
    whole = lambda: ", ".join(p for p in [order(), "i"] if p)
    return rnd.choice([
        lambda: f"count({distinct}{x}){tail}", lambda: f"min({x}){tail}", lambda: f"max({x}){tail}", lambda: f"sum({distinct}{y}){tail}", lambda: f"avg({distinct}{rnd.choice([x, y, y])}){tail}",
        lambda: f"sum({x}){tail}", lambda: f"any_value({x} ORDER BY i){tail}", lambda: f"first({x} ORDER BY {whole()}){tail}", lambda: f"last({x} ORDER BY {whole()}){tail}",
        lambda: f"hash(list({x} ORDER BY {whole()}){tail}::VARCHAR)", lambda: f"list_sort(list(DISTINCT {x}){tail})", lambda: f"list(DISTINCT {y} ORDER BY {y}{rnd.choice(['', ' DESC', ' NULLS FIRST'])}){tail}",
        lambda: f"hash(string_agg({x}, '-' ORDER BY {whole()}){tail})", lambda: f"string_agg(DISTINCT s, ',' ORDER BY s{rnd.choice(['', ' DESC'])}){tail}",
        lambda: f"median({distinct}{x}){tail}", lambda: f"quantile_cont({y}, {rnd.choice(['0.3', '[0.1, 0.5, 1.0]', '-0.2'])}){tail}", lambda: f"quantile_disc({x}, {rnd.choice(['0.3', '[0, 0.5, 0.99]', '-0.2'])}){tail}",
        lambda: f"mad({rnd.choice([x, y])}){tail}", lambda: f"entropy({x}){tail}", lambda: f"histogram({x}){tail}", lambda: f"histogram({y}, [-10, 0, 5.5]){tail}", lambda: f"count_if({rnd.choice(['b', 'i32 > 1', 'd1 = d'])}){tail}",
        lambda: f"arg_min({x}, i){tail}", lambda: f"arg_max(i, {y} * 10000 + i){tail}", lambda: f"arg_max(i, i, {rnd.randint(1, 5)}){tail}", lambda: f"min({y}, {rnd.randint(1, 5)}){tail}", lambda: f"max({x}, 3){tail}",
        lambda: f"bit_and({rnd.choice(['i8', 'i32', 'i64', 'u8', 'huge::HUGEINT'])}){tail}", lambda: f"bit_or({rnd.choice(['i8', 'i32', 'i64', 'u8', 'huge::HUGEINT'])}){tail}", lambda: f"bit_xor({rnd.choice(['i8', 'i32', 'i64', 'u8', 'huge::HUGEINT'])}){tail}",
        lambda: f"bool_and({rnd.choice(['b', 'i32 > -5'])}){tail}", lambda: f"bool_or(b){tail}", lambda: f"{rnd.choice(['stddev', 'stddev_pop', 'variance', 'var_pop', 'skewness', 'kurtosis', 'sem', 'kahan_sum', 'favg'])}({distinct}{rnd.choice(['i8', 'i32', 'd1', 'd', 'f', 'u8'])}){tail}",
        lambda: f"{rnd.choice(['corr', 'covar_pop', 'covar_samp', 'regr_slope', 'regr_r2', 'regr_count', 'regr_intercept', 'regr_avgx', 'regr_sxy'])}({rnd.choice(['i8', 'd', 'd1'])}, {rnd.choice(['i16', 'i32', 'f'])}){tail}",
        lambda: f"product({rnd.choice(['i32', 'd / 10'])} ORDER BY i){tail}", lambda: f"count(*){tail}", lambda: f"mode({x} ORDER BY {x}, i){tail}", lambda: f"bitstring_agg(i32, -3, 3){tail}", lambda: f"count(DISTINCT ({x}, i32)){tail}",
    ])()


def query():
    file = f"'{path}'"
    where = rnd.choice(["", "", " WHERE i % 2 = 0", " WHERE i32 > 0", " WHERE false", " WHERE i < 40"])
    shape = rnd.random()
    if shape < 0.2: return f"SELECT {', '.join(aggregate() for _ in range(rnd.randint(1, 4)))} FROM {file}{where}"
    if shape < 0.4:
        return f"SELECT i, {', '.join(aggregate(True) for _ in range(rnd.randint(1, 2)))} FROM {file}{where or ' WHERE i < 300'} ORDER BY i"
    keys = list(dict.fromkeys(key() for _ in range(rnd.randint(1, 3))))
    named = ", ".join(f"{k} AS k{n}" for n, k in enumerate(keys))
    listed = ", ".join(keys)
    how = rnd.choice([listed, listed, "ALL", f"ROLLUP ({listed})", f"CUBE ({listed})", f"GROUPING SETS (({listed}), (), ({keys[0]}))"])
    level = f", GROUPING({listed})" if "(" in how and how[:2] in ("RO", "CU", "GR") else ""
    having = f" HAVING {rnd.choice(['count(*) > 5', 'sum(i32) > 0', 'max(i) % 2 = 0', 'count(DISTINCT s) > 2'])}" if rnd.random() < 0.25 else ""
    return f"SELECT {named}{level}, {', '.join(aggregate() for _ in range(rnd.randint(1, 3)))} FROM {file}{where} GROUP BY {how}{having}"


def shown(v):
    """The text of a value, with numbers to 9 digits, and what rounding left of nothing as 0."""
    if v is None or v == "NULL": return "NULL"
    v = v.replace("'", "").replace('"', "").replace("\\", "")
    def close(m):
        x = float(m[0])
        return "inf" if math.isinf(x) else f"{x:.9g}" if abs(x) > 1e-12 else "0"
    return re.sub(r"(?<![\w:.-])-?\d+\.\d+(e[+-]?\d+)?(?![\w:.])|(?<![\w:.-])-?\d+e[+-]?\d+(?![\w:.])", close, v)


def compare(sql):
    ours = subprocess.run([iceblood, "--no-init", "--mode", "json", "--file", "/dev/stdin"], input=f"SELECT columns(*)::VARCHAR FROM ({sql}) q", text=True, capture_output=True, timeout=120)
    try:
        cursor = con.cursor()
        cursor.execute("SET timezone = 'UTC'")
        theirs = sorted(tuple(shown(v) for v in r) for r in cursor.execute(f"SELECT columns(*)::VARCHAR FROM ({sql}) q").fetchall())
    except duckdb.Error as e:
        return ("duckdb refuses", sql, str(e)[:200]) if ours.returncode == 0 else ("both refuse", sql, "")
    if ours.returncode: return ("refused", sql, ours.stderr.strip()[:300])
    rows = json.loads(ours.stdout, object_pairs_hook=lambda ps: [v for _, v in ps]) if ours.stdout.strip() else []
    mine = sorted(tuple(shown(v) for v in r) for r in rows)
    if mine == theirs: return ("equal", sql, "")
    for a, b in zip(theirs, mine):
        if a != b:
            spot = next((n for n in range(min(len(a), len(b))) if a[n] != b[n]), 0)
            return ("differs", sql, f"{len(theirs)} and {len(mine)} rows, column {spot + 1}: {a[spot][:200]} is {b[spot][:200]}; keys {b[:spot][:3]}")
    return ("differs", sql, f"{len(theirs)} and {len(mine)} rows")


counts = {}
with ThreadPoolExecutor(os.cpu_count()) as pool:
    for kind, sql, why in pool.map(compare, [query() for _ in range(many)]):
        counts[kind] = counts.get(kind, 0) + 1
        if kind == "differs" or kind == "refused" and "--refused" in sys.argv: print(f"-- {kind}: {why}\n{sql.replace(path, 't.parquet')};")
print(counts)
sys.exit(1 if counts.get("differs") else 0)
