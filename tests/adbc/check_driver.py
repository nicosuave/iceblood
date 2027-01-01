"""The driver against standin.py: types, streams, compression, errors, metadata, options, cancelling."""
import threading

import standin
from common import *

conn = connect()
check("one row", lambda: alive(conn))


def big(streams, compression):
    t = query(conn, "big 1000000", max_streams=streams, compression=compression)
    assert t.equals(standin.big_table(1_000_000))


for compression in ["none", "lz4", "zstd", "auto"]:
    for streams in [1, 3, 8]:
        check(f"a million rows, {compression}, {streams} streams", lambda: big(streams, compression))


def types(compression):
    t = query(conn, "types", compression=compression)
    assert t.schema.equals(standin.every_type().schema), t.schema
    assert t.equals(standin.every_type())


for compression in ["none", "lz4", "zstd"]:
    check(f"every type, {compression}", lambda: types(compression))
check("no rows", lambda: query(conn, "select 1::bigint as a, 'x' as b where false").schema.names)

refuse("bad SQL", lambda: query(conn, "selec 1"), "syntax", "42000")
for streams in [1, 8]:
    refuse(f"a result that breaks off, {streams} streams", lambda: query(conn, "from big 2000000 breaks", max_streams=streams), "storage fell over", "58030")
    # It may be a write that was made, for all that the driver knows.
    refuse(f"the same of another statement, {streams} streams", lambda: query(conn, "big 2000000 breaks", max_streams=streams), "storage fell over", "08007")
check("a query after errors", lambda: alive(conn))
refuse("no server", lambda: connect("http://127.0.0.1:1"), "can't connect")
refuse("token without uri", lambda: connect("", **{"adbc.iceblood.token": "secret"}), "adbc.iceblood.token")
refuse("local option with uri", lambda: connect(URL, **{"adbc.iceblood.folder": "/tmp"}), "adbc.iceblood.folder")

check("GetInfo", lambda: conn.adbc_get_info())
check("GetTableTypes", lambda: conn.adbc_get_table_types())


def objects(depth, **filters):
    t = conn.adbc_get_objects(depth=depth, **filters).read_all()
    t.validate(full=True)
    [catalog] = t.to_pylist()
    return {(s["db_schema_name"], x["table_name"]): [c["column_name"] for c in x["table_columns"] or []]
            for s in catalog["catalog_db_schemas"] or [] for x in s["db_schema_tables"] or []}


def all_objects():
    names = standin.TABLE.names
    assert objects("all") == {("sales", "orders"): names, ("sales", "items"): names, ("sales.eu", "orders"): names}
    assert objects("tables") == {("sales", "orders"): [], ("sales", "items"): [], ("sales.eu", "orders"): []}
    assert objects("db_schemas") == {} and objects("catalogs") == {}


def some_objects():
    got = objects("all", db_schema_filter="sales", table_name_filter="ord%", column_name_filter="am_unt")
    assert got == {("sales", "orders"): ["amount"]}, got
    assert objects("tables", table_types_filter=["view"]) == {}


def table_schema():
    assert conn.adbc_get_table_schema("orders", db_schema_filter="sales.eu").equals(standin.TABLE)


def execute_schema():
    with conn.cursor() as cur:
        assert cur.adbc_execute_schema("select 1 as a").names == ["a"]


check("GetObjects at every depth", all_objects)
check("GetObjects with filters", some_objects)
check("GetTableSchema", table_schema)
check("ExecuteSchema", execute_schema)


def options():
    with conn.cursor() as cur:
        s = cur.adbc_statement
        s.set_options(**{"adbc.iceblood.max_streams": 5})
        assert s.get_option_int("adbc.iceblood.max_streams") == 5
        assert s.get_option("adbc.iceblood.compression") == "auto"
        for bad in [-5, 0, 900, 2**63 - 1, -2**63]:
            refuse(f"max_streams {bad}", lambda: s.set_options(**{"adbc.iceblood.max_streams": bad}), "1 to 64")
        refuse("an unknown option", lambda: s.get_option("nope"), "no option nope")
        refuse("no query", lambda: cur.execute(""), "no query")
    assert conn.adbc_connection.get_option("uri") == URL


check("options", options)

check("cancel before an answer", lambda: cancel_running(conn, "hang", 0.5))
check("cancel in the middle of a result", lambda: cancel_running(conn, "big 2000000 slow", 0.5))
check("a query after cancelling", lambda: alive(conn))


def close_early():
    with conn.cursor() as cur:
        cur.execute("big 2000000 slow")
        assert cur.fetchone()[0] == 0


check("close a result early", close_early)
check("a query after that", lambda: alive(conn))


def one_value(k, i):
    assert query(conn, f"select {k * 1000 + i} as v")["v"][0].as_py() == k * 1000 + i


check("8 threads on one connection", lambda: in_threads(one_value))


def many_results():
    cursors = [conn.cursor() for _ in range(12)]
    for i, cur in enumerate(cursors):
        cur.execute(f"big {200_000 + i}")
    readers = [cur.fetch_record_batch() for cur in cursors]
    rows, live = [0] * 12, set(range(12))
    while live:
        for i in list(live):
            try:
                rows[i] += readers[i].read_next_batch().num_rows
            except StopIteration:
                live.discard(i)
    assert rows == [200_000 + i for i in range(12)], rows
    for cur in cursors:
        cur.close()


check("12 results read in turn", many_results)


def outlive():
    """A column must stay valid after its batch, result and connection are gone."""
    c = connect()
    with c.cursor() as cur:
        cur.execute("types")
        reader = cur.fetch_record_batch()
        batch = reader.read_next_batch()
        kept = batch.column("list"), batch.column("dictionary")
        del batch
        reader.close()
    c.close()
    assert [k.to_pylist() for k in kept] == [[[1, 2], None, []], ["a", None, "b"]]


check("columns outlive their connection", outlive)
conn.close()
finish()
