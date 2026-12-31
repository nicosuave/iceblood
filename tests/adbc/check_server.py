"""The driver against `iceblood serve` over the tables of make_tables.py.

    python check_server.py URL DIRECTORY
"""
import datetime
import sys
import time

import duckdb
import pandas
import polars
import pyarrow.compute as pc
import pyarrow.parquet as pq

from common import *

want = pq.read_table(sys.argv[2] + "/items.parquet")
conn = connect()


def whole_table(streams, compression):
    start = time.time()
    got = query(conn, "select * from items", max_streams=streams, compression=compression)
    took = time.time() - start
    assert got.num_rows == want.num_rows
    got = got.sort_by("id")
    for name in want.schema.names:
        assert got[name].cast(want[name].type).equals(want[name]), name
    return f"{took:.2f}s, {got.nbytes / 1e6:.0f} MB"


for compression in ["none", "lz4", "zstd"]:
    for streams in [1, 4, 8]:
        check(f"every value, {compression}, {streams} streams", lambda: whole_table(streams, compression))


def ordered():
    assert query(conn, "select id from items order by id")["id"].equals(want["id"])


check("order across streams", ordered)
check("a limit alone", lambda: query(conn, "select * from items limit 1").num_rows)
check("no rows", lambda: query(conn, "select id, mode from items where id < 0").schema.names)
refuse("bad SQL", lambda: query(conn, "selec 1"), "42000")
refuse("no such table", lambda: query(conn, "select * from nope"), "42P01")
refuse("no such column", lambda: query(conn, "select nope from items"), "42000")


def objects():
    t = conn.adbc_get_objects(depth="all").read_all()
    t.validate(full=True)
    [catalog] = t.to_pylist()
    got = {(s["db_schema_name"], x["table_name"]): [c["column_name"] for c in x["table_columns"]]
           for s in catalog["catalog_db_schemas"] for x in s["db_schema_tables"]}
    names = want.schema.names
    assert got == {("main", "items"): names, ("sales", "orders"): names}, got


check("GetObjects", objects)
check("GetTableSchema", lambda: conn.adbc_get_table_schema("orders", db_schema_filter="sales").names)
check("GetTableSchema without a namespace", lambda: conn.adbc_get_table_schema("items").names)
refuse("GetTableSchema of no table", lambda: conn.adbc_get_table_schema("nope"), "42P01")


def counts():
    return dict(sorted((x["values"], x["counts"]) for x in pc.value_counts(want["mode"]).to_pylist() if x["values"]))


COUNT = "select mode, count(*) as n from items where mode is not null group by mode order by mode"


def in_polars():
    assert dict(polars.read_database(COUNT, conn).iter_rows()) == counts()


def in_pandas():
    frame = pandas.read_sql(COUNT, conn)
    assert dict(zip(frame["mode"], frame["n"])) == counts()


def in_duckdb():
    with conn.cursor() as cur:
        cur.execute("select id from items")
        rows = cur.fetch_record_batch()
        assert duckdb.sql("select count(*), sum(id) from rows").fetchall() == [(want.num_rows, pc.sum(want["id"]).as_py())]


check("Polars", in_polars)
check("pandas", in_pandas)
check("DuckDB", in_duckdb)


def cancel_reading():
    with conn.cursor() as cur:
        cur.execute("select a.*, b.price as p from items a join items b on a.id = b.id")
        reader = cur.fetch_record_batch()
        reader.read_next_batch()
        cur.adbc_cancel()
        try:
            reader.read_all()
            return "all had arrived"
        except Exception as e:
            assert "cancel" in str(e).lower(), e
        finally:
            reader.close()


def close_early():
    with conn.cursor() as cur:
        cur.execute("select * from items")
        return cur.fetch_record_batch().read_next_batch().num_rows


check("cancel while reading", cancel_reading)
check("cancel a long join", lambda: cancel_running(conn, "select count(*) from items a, items b where a.price < b.price and a.qty > b.qty", 0.7))
check("close a result early", close_early)
check("a query after those", lambda: alive(conn))


def one_value(k, i):
    assert query(conn, f"select {k * 1000 + i} as v")["v"][0].as_py() == k * 1000 + i


def small_queries():
    start = time.time()
    for _ in range(1500):
        query(conn, "select 1 as x")
    return f"{(time.time() - start) / 1.5:.2f} ms each"


check("8 threads on one connection", lambda: in_threads(one_value))
check("1,500 small queries in a row", small_queries)
conn.close()
finish()
