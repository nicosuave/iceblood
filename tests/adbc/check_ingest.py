"""Bulk ingestion, several rows of parameters and prepared statements, with the engine in this process and beside a server.

    python check_ingest.py [URL [READ_ONLY_URL]]

The first server, without which its part is left out, allows writes. What the validation suite in validation/ checks isn't repeated here.
"""
import pathlib
import tempfile
import threading
import time

import pyarrow as pa

from common import *

FOLDER = tempfile.TemporaryDirectory()
# Where the tables are: in FOLDER, or with the server of `uri`.
there = False


def inside(autocommit=True, **options):
    if there:
        return dbapi.connect(driver=LIB, db_kwargs={"uri": URL, **{f"adbc.iceblood.{k}": str(v) for k, v in options.items()}}, autocommit=autocommit)
    options = {"folder": FOLDER.name, "init": "none", **options}
    return dbapi.connect(driver=LIB, db_kwargs={f"adbc.iceblood.{k}": str(v) for k, v in options.items()}, autocommit=autocommit)


def rows(cur, sql, *values):
    cur.execute(sql, list(values) or None)
    return cur.fetchall()


def shapes():
    """Columns that the engine keeps in another form than they come in."""
    table = pa.table({
        "l": pa.array([[1, 2], None, []], pa.list_(pa.int32())),
        "s": pa.array([{"a": 1, "b": "x"}, None, {"a": None, "b": "z"}], pa.struct([("a", pa.int64()), ("b", pa.string())])),
        "ll": pa.array([[["q"], []], [], None], pa.list_(pa.list_(pa.string()))),
        "d": pa.array(["u", None, "u"]).dictionary_encode(),
        "f": pa.array([[1.0, 2.0], [3.0, 4.0], None], pa.list_(pa.float32(), 2)),
        "h": pa.array([1, None, 3], pa.float16()),
        "n": pa.nulls(3),
        "t": pa.array([0, None, 86399999999999], pa.time64("ns")),
    })
    # A slice, so that nothing starts at the front of its buffers.
    twice = pa.concat_tables([table, table]).combine_chunks().slice(2, 4)
    with inside() as conn, conn.cursor() as cur:
        assert cur.adbc_ingest("shapes", twice) == 4
        got = query(conn, "select l, s, ll, d, f, h, n from shapes").to_pylist()
        assert got == twice.drop(["t"]).to_pylist(), got
        assert rows(cur, "select t::varchar from shapes") == [("23:59:59.999999999",), ("00:00:00",), (None,), ("23:59:59.999999999",)]


def under_nulls():
    """Keys of dictionaries inside of nulls. pyarrow leaves 0 there, which an empty dictionary doesn't have."""
    word = pa.dictionary(pa.int32(), pa.string())
    f = pa.struct([("f", word)])
    columns = {
        "struct": pa.array([None], f),
        "struct and value": pa.array([None, {"f": None}], f),
        "list": pa.array([[None]], pa.list_(f)),
        "large list": pa.array([[None], None, []], pa.large_list(f)),
        "fixed list": pa.array([None, [None, None]], pa.list_(f, 2)),
        "two levels": pa.array([None, {"g": None}, {"g": {"f": None}}], pa.struct([("g", f)])),
        "some values": pa.array([{"f": "a"}, None, {"f": "b"}, {"f": None}], f),
    }
    keys = pa.DictionaryArray.from_arrays(pa.array([1, 50_000_000, -1, 0], pa.int32()), pa.array(["a", "b"]), safe=False)
    hidden = pa.array([False, True, True, False])
    columns["far key in a struct"] = pa.StructArray.from_arrays([keys], ["f"], mask=hidden)
    columns["far keys in a list"] = pa.ListArray.from_arrays(pa.array([0, 1, 3, 4], pa.int32()), keys, mask=pa.array([False, True, False]))
    want = {"far key in a struct": [{"f": "b"}, None, None, {"f": "a"}], "far keys in a list": [["b"], None, ["a"]]}
    with inside() as conn, conn.cursor() as cur:
        for name, column in columns.items():
            table = pa.table({"v": column})
            assert cur.adbc_ingest("under_nulls", table, mode="replace") == len(column), name
            got = query(conn, "select v from under_nulls").column(0).to_pylist()
            assert got == (want.get(name) or column.to_pylist()), (name, got)
        shown = pa.StructArray.from_arrays([keys], ["f"], mask=pa.array([False, True, False, False]))
        refuse("ingestion: a key outside its dictionary that shows", lambda: cur.adbc_ingest("outside", pa.table({"v": shown})), "dictionary")
        refuse("ingestion: a key outside its dictionary", lambda: cur.adbc_ingest("outside", pa.table({"v": keys})), "dictionary")


def failures_leave_nothing():
    def broken():
        yield pa.record_batch({"a": [1, 2]})
        raise ValueError("no more")

    with inside() as conn, conn.cursor() as cur:
        refuse("ingestion: a stream that fails", lambda: cur.adbc_ingest("broken", pa.RecordBatchReader.from_batches(pa.schema([("a", pa.int64())]), broken())), "no more")
        refuse("ingestion: its table is gone", lambda: rows(cur, "select * from broken"), "42P01")
        rows(cur, "create table strict (a int not null)")
        refuse("ingestion: null into NOT NULL", lambda: cur.adbc_ingest("strict", pa.table({"a": [1, None]}), mode="append"), "can't be null")
        refuse("ingestion: a value that doesn't fit", lambda: cur.adbc_ingest("strict", pa.table({"a": [1, 2**40]}), mode="append"), "DataError")
        refuse("ingestion: a column that isn't there", lambda: cur.adbc_ingest("strict", pa.table({"b": [1]}), mode="append"), "ALREADY_EXISTS")
        refuse("ingestion: a map", lambda: cur.adbc_ingest("maps", pa.table({"m": pa.array([[("a", 1)]], pa.map_(pa.string(), pa.int64()))})), "NOT_IMPLEMENTED")
        assert rows(cur, "select count(*) from strict") == [(0,)]
        # The connection goes on.
        assert cur.adbc_ingest("strict", pa.table({"a": [3]}), mode="append") == 1


def names():
    with inside() as conn, conn.cursor() as cur:
        assert cur.adbc_ingest('we"ird name', pa.table({'c"1': [1], "select": [2]})) == 1
        assert rows(cur, 'select "c""1", "select" from "we""ird name"') == [(1, 2)]
        rows(cur, "create table wide (a int, b text, c int)")
        assert cur.adbc_ingest("wide", pa.table({"b": ["x"], "a": [1]}), mode="append") == 1
        assert rows(cur, "select * from wide") == [(1, "x", None)]
        # A temporary table hides one of the same name, but not from ingestion.
        rows(cur, "create table twice (a int)")
        cur.adbc_ingest("twice", pa.table({"a": [1]}), temporary=True)
        cur.adbc_ingest("twice", pa.table({"a": [2]}), mode="append")
        cur.adbc_ingest("twice", pa.table({"a": [3]}), mode="append", temporary=True)
        assert rows(cur, "select a from twice order by 1") == [(1,), (3,)]
        assert rows(cur, f"select a from {conn.adbc_current_catalog}.main.twice") == [(2,)]
        assert rows(cur, "create table temp.main.full_name (a int)") == []
        # Over uri, the server answers for information_schema.
        if not there:
            assert rows(cur, "select table_type from information_schema.tables where table_name = 'full_name'") == [("LOCAL TEMPORARY",)]


def in_transaction():
    with inside() as conn, conn.cursor() as cur, inside(autocommit=False) as mine, mine.cursor() as m:
        rows(cur, "create table tx (a bigint)")
        m.adbc_ingest("tx", pa.table({"a": [1, 2]}), mode="append")
        assert rows(m, "select count(*) from tx") == [(2,)] and rows(cur, "select count(*) from tx") == [(0,)]
        mine.rollback()
        m.adbc_ingest("tx", pa.table({"a": [1, 2]}), mode="append")
        mine.commit()
        assert rows(cur, "select count(*) from tx") == [(2,)]
        m.adbc_ingest("tx", pa.table({"a": [3]}), mode="append")
        refuse("ingestion: a failure in a transaction", lambda: m.adbc_ingest("tx", pa.table({"a": ["x"]}), mode="append"), "DataError")
        mine.rollback()
        assert rows(cur, "select count(*) from tx") == [(2,)]


def large():
    """More than the memory limit, and so several INSERTs."""
    n = 200_000
    batch = pa.record_batch({"i": pa.array(range(n)), "s": pa.array([f"text number {i} with some length" for i in range(n)])})
    with inside(memory=256) as conn, conn.cursor() as cur:
        assert cur.adbc_ingest("large", pa.RecordBatchReader.from_batches(batch.schema, (batch for _ in range(40)))) == 40 * n
        assert rows(cur, "select count(*), sum(i)::bigint, count(distinct i) from large") == [(40 * n, 40 * n * (n - 1) // 2, n)]


def most_memory(f):
    """Runs `f` and returns by how many MB it raised the process's memory at most, or 0 where Linux doesn't tell."""
    def told(key):
        return int(next(line for line in open("/proc/self/status") if line.startswith(key)).split()[1]) // 1000

    if sys.platform != "linux":
        f()
        return 0
    pathlib.Path("/proc/self/clear_refs").write_text("5")
    before = told("VmRSS")
    f()
    return told("VmHWM") - before


def small_dictionary():
    """Decoded, its texts take 500 MB."""
    n, size = 16_000, 65_536
    words = pa.DictionaryArray.from_arrays(pa.array([i % 2 for i in range(n)], pa.int32()), pa.array(["x" * size, "y"]))
    # Nested values are written out, a part of the batch at a time. Uploads to a server have the texts of their rows.
    nested = pa.table({"i": pa.array(range(n)), "v": pa.StructArray.from_arrays([words], ["s"])})
    sources = [("words", pa.table({"i": nested["i"], "s": words}), "s", 900 if there else 250), ("nested_words", nested, "v.s", 900), ("nested_batch", nested.to_batches()[0], "v.s", 900)]
    with inside(memory=200) as conn, conn.cursor() as cur:
        for name, source, text, most in sources:
            took = most_memory(lambda: cur.adbc_ingest(name, source))
            assert took < most, f"{name} took {took} MB"
            assert rows(cur, f"select count(*), sum(i)::bigint, sum(length({text}))::bigint, sum(case when length({text}) = {size} then i end)::bigint from {name}") == [(n, n * (n - 1) // 2, n // 2 * (size + 1), n * (n - 2) // 4)]


def cancelled():
    batch = pa.record_batch({"i": pa.array(range(100_000))})

    def endless():
        while True:
            time.sleep(0.01)
            yield batch

    with inside() as conn, conn.cursor() as cur:
        threading.Timer(0.5, cur.adbc_cancel).start()
        refuse("ingestion: cancelled", lambda: cur.adbc_ingest("endless", pa.RecordBatchReader.from_batches(batch.schema, endless())), "57014")
        refuse("ingestion: the cancelled table is gone", lambda: rows(cur, "select * from endless"), "42P01")
        alive(conn)


def several_rows(conn, name):
    with conn.cursor() as cur:
        rows(cur, f"create table {name} (a int, b text)")
        cur.executemany(f"insert into {name} values (?, ?)", [(1, "x"), (2, None), (3, "z")])
        assert cur.rowcount == 3, cur.rowcount
        refuse(f"several rows of parameters: one that fails, {name}", lambda: cur.executemany(f"insert into {name} values (?::int, 'n')", [("7",), ("x",)]), "row 2")
        assert rows(cur, f"select a, b from {name} order by a") == [(1, "x"), (2, None), (3, "z")]
        for empty in (pa.record_batch({"a": pa.array([], pa.int32())}), pa.table({"a": pa.array([], pa.int32())})):
            cur.execute(f"select a from {name} where a = ?", empty)
            assert cur.fetch_arrow_table().equals(pa.table({"a": pa.array([], pa.int32())})), "a query for no row of values"
        refuse(f"a list as a parameter, {name}", lambda: cur.execute("select ?", [[1, 2]]), "parameter 1", "NOT_IMPLEMENTED")


def prepared():
    with inside() as conn, conn.cursor() as cur:
        rows(cur, "create table typed (a int, b text, c decimal(10, 2), d timestamptz)")
        typed = [pa.int32(), pa.string(), pa.decimal128(10, 2), pa.timestamp("us", "UTC")]
        assert cur.adbc_prepare("insert into typed values (?, ?, ?, ?)").types == ([pa.null()] * 4 if there else typed)
        assert cur.adbc_prepare("select a from typed where a = ? and c < ?").types == ([pa.null()] * 2 if there else [typed[0], typed[2]])
        assert cur.adbc_prepare("select ?").types == [pa.null()]
        if there:
            assert cur.adbc_prepare("selec 1") is None, "only the server knows its syntax"
        else:
            refuse("prepare: a slip in the SQL", lambda: cur.adbc_prepare("selec 1"), "42000")
        for step in (f"use {conn.adbc_current_catalog}", "set timezone = 'UTC'", "begin", "rollback"):
            rows(cur, step)


def place():
    with inside() as conn, conn.cursor() as cur:
        rows(cur, "create schema if not exists second")
        rows(cur, "attach ':memory:' as other")
        assert (conn.adbc_current_catalog, conn.adbc_current_db_schema) == ("remote" if there else "iceberg", "main")
        conn.adbc_current_db_schema = "second"
        rows(cur, "create table here (a int not null, b int, unique (b))")
        found = conn.adbc_get_objects(depth="all", catalog_filter=conn.adbc_current_catalog, db_schema_filter=conn.adbc_current_db_schema).read_all().to_pylist()
        table = found[0]["catalog_db_schemas"][0]["db_schema_tables"][0]
        assert [c["xdbc_is_nullable"] for c in table["table_columns"]] == ["NO", "YES"], table
        assert [(c["constraint_type"], c["constraint_column_names"]) for c in table["table_constraints"]] == [("UNIQUE", ["b"])], table
        rows(cur, "use other")
        assert conn.adbc_current_catalog == "other"
        for wrong in ("nowhere", "remote" if not there else "iceberg"):
            refuse(f"no catalog {wrong}", lambda: setattr(conn, "adbc_current_catalog", wrong), "NOT_FOUND")
        assert conn.adbc_current_catalog == "other"


def rows_for_a_query():
    with inside() as conn, conn.cursor() as cur:
        assert query(conn, "select ?::int * 2 as twice", pa.record_batch({"a": [1, 2, None]})).column(0).to_pylist() == [2, 4, None]


def all_checks(where):
    check(f"ingestion{where}: nested, dictionary and other columns", shapes)
    check(f"ingestion{where}: dictionaries under nulls", under_nulls)
    check(f"ingestion{where}: failures leave nothing behind", failures_leave_nothing)
    check(f"ingestion{where}: names, order of columns, temporary tables", names)
    check(f"ingestion{where}: transactions", in_transaction)
    check(f"ingestion{where}: more than fits into memory", large)
    check(f"ingestion{where}: a small dictionary of long texts", small_dictionary)
    check(f"ingestion{where}: cancelling", cancelled)
    with inside() as conn:
        check(f"several rows of parameters{where}", lambda: several_rows(conn, "from_client"))
    check(f"several rows of parameters for a query{where}", rows_for_a_query)
    check(f"prepared statements{where}", prepared)
    check(f"current catalog and schema, constraints{where}", place)


def without_writes():
    """The server refuses, and the connection goes on."""
    with dbapi.connect(driver=LIB, db_kwargs={"uri": sys.argv[2]}, autocommit=True) as conn, conn.cursor() as cur:
        refuse("ingestion into a server without --allow-writes", lambda: cur.adbc_ingest("sent", pa.table({"a": [1]})), "")
        alive(conn)


all_checks("")
if len(sys.argv) > 1:
    there = True
    all_checks(" over uri")
if len(sys.argv) > 2:
    check("ingestion over uri: a server that takes no writes", without_writes)
finish()
