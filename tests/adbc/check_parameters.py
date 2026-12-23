"""Query parameters through the driver and `iceblood serve`, over the tables of make_tables.py.

    python check_parameters.py URL DIRECTORY
"""
import datetime
import math
import sys
from decimal import Decimal

import polars
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from common import *

want = pq.read_table(sys.argv[2] + "/items.parquet")
conn = connect()


def round_trip(value, type=None):
    values = [value] if type is None else pa.record_batch({"p": pa.array([value], type)})
    return query(conn, "select ? as v", values)["v"][0].as_py()


def same(name, value, type=None):
    def run():
        got = round_trip(value, type)
        assert got == value, got

    check(name, run)


for t in [pa.int8(), pa.int16(), pa.int32(), pa.int64()]:
    same(str(t), -5, t)
for t in [pa.uint8(), pa.uint16(), pa.uint32()]:
    same(str(t), 5, t)
same("the largest uint64", 2**64 - 1, pa.uint64())
same("the smallest int64", -(2**63))
same("float", 1.5, pa.float32())
same("double", 1e300)
same("infinity", math.inf)
same("true", True)
same("false", False)
same("text with quotes", "ünï 'q'; drop")
same("empty text", "")
same("long text", "x" * 200_000)
same("large_string", "a", pa.large_string())
same("string_view", "a" * 20, pa.string_view())
same("decimal(12,2)", Decimal("-12.34"), pa.decimal128(12, 2))
same("decimal(38,9)", Decimal("12345678901234567890123456789.123456789"), pa.decimal128(38, 9))
same("date32", datetime.date(1960, 2, 3))
same("date64", datetime.date(1960, 2, 3), pa.date64())
same("timestamp in us", datetime.datetime(2020, 1, 2, 3, 4, 5, 678))
same("timestamp in s", datetime.datetime(2020, 1, 2), pa.timestamp("s"))
same("timestamp in ns", datetime.datetime(2020, 1, 2, 3), pa.timestamp("ns"))
same("dictionary", "q", pa.dictionary(pa.int32(), pa.string()))
for t in [pa.int64(), pa.string(), pa.null(), pa.date32(), pa.decimal128(10, 2), pa.float64(), pa.bool_(), pa.timestamp("us")]:
    same(f"a null {t}", None, t)


def nanoseconds():
    column = pa.array([1_577_934_245_000_000_123], pa.timestamp("ns"))
    assert query(conn, "select ? as v", pa.record_batch({"p": column}))["v"].combine_chunks().equals(column)


check("every nanosecond", nanoseconds)
refuse("a date64 with a time of day", lambda: query(conn, "select ?", pa.record_batch({"p": pa.array([1], pa.date64())})), "22003")
refuse("too few values", lambda: query(conn, "select ? + ?", [1]), "42P02")
refuse("too many values", lambda: query(conn, "select ?", [1, 2]), "08P01")
refuse("no values", lambda: query(conn, "select ?"), "42P02")


def filters():
    first = datetime.date(1975, 1, 1)
    [got] = query(conn, "select count(*) as n, sum(qty) as s from items where mode = ? and day < ? and price between ? and ?", ["AIR", first, 10.0, 20.0]).to_pylist()
    rows = want.filter((pc.field("mode") == "AIR") & (pc.field("day") < first) & (pc.field("price") >= 10.0) & (pc.field("price") <= 20.0))
    assert got == {"n": rows.num_rows, "s": pc.sum(rows["qty"]).as_py()}, got
    return f"{rows.num_rows} rows"


def limits():
    assert query(conn, "select id from items where id >= $2 order by id limit $1 offset $3", [3, 100, 2])["id"].to_pylist() == [102, 103, 104]


def in_list():
    assert sorted(query(conn, "select id from items where id in (?, ?, ?)", [7, 1_999_999, -1])["id"].to_pylist()) == [7, 1_999_999]


def decimals():
    n = pc.sum(pc.equal(want["qty"], Decimal("5.00"))).as_py()
    assert query(conn, "select count(*) as n from items where qty = ?", [Decimal("5.00")])["n"][0].as_py() == n


def stays_a_value():
    assert query(conn, "select count(*) as n from items where mode = ?", ["AIR' or '1'='1"])["n"][0].as_py() == 0


def many_streams():
    assert query(conn, "select * from items where id >= ?", [0]).num_rows == want.num_rows


def execute_schema():
    with conn.cursor() as cur:
        assert cur.adbc_execute_schema("select ? as a, ? as b, id from items", [1, "x"]).names == ["a", "b", "id"]


def add(k, i):
    assert query(conn, "select ? + ? as v", [k * 1000, i])["v"][0].as_py() == k * 1000 + i


check("filters", filters)
check("LIMIT and OFFSET, numbered", limits)
check("IN", in_list)
check("a decimal", decimals)
check("SQL in a value stays a value", stays_a_value)
check("a large result", many_streams)
check("ExecuteSchema", execute_schema)
check("Polars", lambda: polars.read_database("select mode, count(*) as n from items where id < ? group by mode", conn, execute_options={"parameters": [1000]}).height)
check("8 threads", lambda: in_threads(add))
conn.close()
finish()
