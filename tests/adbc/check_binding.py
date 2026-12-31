"""What the driver does with parameters before a server sees them, against standin.py."""
import datetime
import decimal

import polars
import pyarrow as pa

from common import *

conn = connect()
LONG = "ünï 'quoted'; drop table x --" * 3


def last_row(values, type=None):
    """A column whose third row is the one to bind, so that offsets matter."""
    return pa.array(values, type)


ROWS = pa.record_batch({
    "int64": last_row([1, 2, -3], pa.int64()), "int8": last_row([1, 2, -3], pa.int8()), "uint64": last_row([1, 2, 2**63], pa.uint64()),
    "float": last_row([1, 2, 1.5], pa.float32()), "double": last_row([1, 2, -1e300]),
    "bool": last_row([False, False, True]), "null_bool": last_row([True, True, None]),
    "text": last_row(["zz", "y", LONG]), "large": last_row(["zz", "y", LONG], pa.large_string()), "empty": last_row(["a", "b", ""]),
    "short_view": last_row(["zz", "y", "short"], pa.string_view()), "long_view": last_row(["zz" * 20, "y", LONG], pa.string_view()),
    "null_text": last_row(["a", "b", None]), "null_int": last_row([1, 2, None], pa.int32()), "null": pa.nulls(3),
    "decimal": last_row([None, None, decimal.Decimal("-12.34")], pa.decimal128(12, 2)), "date": last_row([None, None, datetime.date(1960, 2, 3)]),
    "micros": last_row([None, None, -5], pa.timestamp("us")), "nanos": last_row([None, None, 7000], pa.timestamp("ns")),
    "binary": last_row([b"a", b"b", b"\0\xff"]), "fixed": last_row([b"ab", b"cd", b"\0\xff"], pa.binary(2)),
    "dictionary": last_row(["p", "q", "r"]).dictionary_encode(),
}).slice(2, 1)


def echo(values):
    got, want = list(query(conn, "echo", values).to_pylist()[0].values()), list(ROWS.to_pylist()[0].values())
    assert got == want, (got, want)


check("a record batch", lambda: echo(ROWS))
check("a table", lambda: echo(pa.table(ROWS)))
check("a stream with empty batches", lambda: echo(pa.RecordBatchReader.from_batches(ROWS.schema, [ROWS.slice(0, 0), ROWS, ROWS.slice(0, 0)])))


def rebinding():
    with conn.cursor() as cur:
        got = []
        for i in range(3):
            cur.execute("select ?::bigint * 2 as x", [i])
            got += cur.fetchall()
        cur.execute("select 5 as x")
        assert got + cur.fetchall() == [(0,), (2,), (4,), (5,)]


check("bind again, then a query without parameters", rebinding)
refuse("by name", lambda: query(conn, "select $a", {"a": 1}), "no names")
check("two rows", lambda: query(conn, "select ?::bigint as x", pa.table({"a": [1, 2]})).column(0).to_pylist() == [1, 2] or 1 / 0)


def no_row():
    got = query(conn, "select ?::bigint as x", pa.table({"a": pa.array([], pa.int64())}))
    assert got.schema == pa.schema([("x", pa.int64())]) and got.num_rows == 0, got


check("a query for no row of values", no_row)


def failing_stream():
    def batches():
        raise ValueError("boom")
        yield

    query(conn, "select ?", pa.RecordBatchReader.from_batches(pa.schema([("a", pa.int64())]), batches()))


refuse("a stream of values that fails", failing_stream, "boom")
check("Polars", lambda: polars.read_database("select ?::int as a", conn, execute_options={"parameters": [3]}).to_dicts())
conn.close()
finish()
