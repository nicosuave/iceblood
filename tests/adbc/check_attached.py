"""The engine in this process beside a server: its session has the server attached as `remote`, the current catalog.

    python check_attached.py URL READ_ONLY_URL

The first server allows writes.
"""
import os
import pathlib
import subprocess
import sys
import tempfile
import warnings

from common import *

READ_ONLY = sys.argv[2]
LONG = "select sum(a.i + b.i) from range(5000000) a(i), range(1000) b(i)"


def open_one(autocommit=True, url=None, **options):
    return dbapi.connect(driver=LIB, db_kwargs={"uri": url or URL, **{f"adbc.iceblood.{k}": str(v) for k, v in options.items()}}, autocommit=autocommit)


def run(conn, *statements):
    with conn.cursor() as cur:
        for s in statements:
            cur.execute(s)


def one(conn, sql, *values):
    return query(conn, sql, list(values) or None).column(0).to_pylist()


other = open_one()
run(other, "create schema shop", "create table shop.orders (id bigint, label varchar)", "insert into shop.orders values (1, 'a'), (2, 'b'), (3, 'c')", "create table here (n int)", "insert into here values (7)")


def session():
    with open_one() as conn:
        assert one(conn, "select count(*) from shop.orders") == [3]
        run(conn, "attach ':memory:' as x", "create table x.t (id bigint, w int)", "insert into x.t values (1, 10), (3, 30)")
        assert one(conn, "select n from here") == one(conn, "select n from remote.here") == [7]
        assert one(conn, "select sum(w) from x.t") == [40]
        run(conn, "use remote.shop")
        assert one(conn, "select id from orders where label = ?", "b") == [2]
        run(conn, "use x")
        assert one(conn, "select sum(w) from t") == [40]
        assert one(conn, "select label from remote.shop.orders order by id") == ["a", "b", "c"]
        run(conn, "insert into remote.shop.orders values (4, 'd')", "delete from remote.shop.orders where id = 4")


def joined():
    with open_one() as conn:
        run(conn, "create temp table t as select * from (values (1, 10), (3, 30)) v(id, w)")
        assert query(conn, "select o.label, t.w from shop.orders o join t on o.id = t.id order by 1").to_pylist() == [{"label": "a", "w": 10}, {"label": "c", "w": 30}]
        run(conn, "create temp table copied as select * from shop.orders")
        assert one(conn, "select count(*) from copied") == [3]
        run(conn, "insert into shop.orders select id + 10, 'x' from t")
        assert one(other, "select id from shop.orders where label = 'x' order by 1") == [11, 13]
        run(conn, "delete from shop.orders where id > 10")


def scripts():
    """Several statements in one text, which a server doesn't take."""
    with open_one() as conn:
        assert one(conn, "create table shop.made (i int); insert into shop.made values (1), (2); select sum(i) from shop.made") == [3]
        run(conn, "drop table shop.made;")


def schema_chosen():
    with open_one() as conn:
        assert (conn.adbc_current_catalog, conn.adbc_current_db_schema) == ("remote", "main")
        run(conn, "use remote.shop")
        assert one(conn, "select current_schema()") == ["shop"] == [conn.adbc_current_db_schema]
        assert one(conn, "select count(*) from orders") == [3]
        refuse("a schema that isn't there", lambda: setattr(conn, "adbc_current_db_schema", "nowhere"), "NOT_FOUND")
        assert conn.adbc_current_db_schema == "shop"
        conn.adbc_current_db_schema = "main"
        assert one(conn, "select n from here") == [7]


def settings():
    """What only the session knows isn't ignored where the server would answer something else."""
    with open_one() as conn:
        run(conn, "set variable k = 2", "create macro twice(a) as 2 * a")
        assert one(conn, "select getvariable('k')") == [2]
        assert one(conn, "select id from shop.orders where id = getvariable('k')") == [2]
        assert one(conn, "select twice(id) from shop.orders order by 1") == [2, 4, 6]
        assert one(conn, "select count(*) from shop.orders") == [3]
    with open_one() as conn:
        run(conn, "set timezone = 'America/New_York'")
        assert one(conn, "select (timestamptz '2026-01-01 12:00:00+00')::varchar from here")[0].startswith("2026-01-01 07:00:00")


def transactions():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        conn = open_one(autocommit=False)
    count = "select count(*) from shop.orders"
    # It is open on the server before the session starts, and goes on there.
    run(conn, "insert into shop.orders values (5, 'e')", "create temp table own as select 1 as v")
    assert one(conn, count) == [4] and one(other, count) == [3]
    assert one(conn, "select v from own") == [1]
    run(conn, "insert into shop.orders values (6, 'f')")
    conn.commit()
    assert one(other, count) == [5]
    run(conn, "delete from shop.orders where id > 3")
    assert one(conn, count) == [3]
    conn.rollback()
    assert one(conn, count) == one(other, count) == [5]
    run(conn, "delete from shop.orders where id > 3")
    conn.commit()
    assert one(other, count) == [3]
    # A failure on the server ends the transaction.
    run(conn, "insert into shop.orders values (7, 'g')")
    refuse("a failure within a transaction", lambda: one(conn, "select nope from shop.orders"), "nope")
    refuse("a commit after it", conn.commit, "")
    conn.rollback()
    assert one(conn, count) == [3]
    run(conn, "insert into shop.orders values (8, 'h')")
    conn.close()
    assert one(other, count) == [3], "closing rolls back"
    # Those of SQL.
    with open_one() as conn:
        run(conn, "begin", "insert into shop.orders values (9, 'i')")
        assert one(conn, count) == [4] and one(other, count) == [3]
        run(conn, "rollback")
        assert one(conn, count) == [3]
        run(conn, "begin", "insert into shop.orders values (9, 'i')", "commit", "delete from shop.orders where id = 9")
        assert one(other, count) == [3]
        run(conn, "attach ':memory:' as x", "create table x.t (i int)", "begin", "insert into x.t values (1)")
        refuse("changes of two databases in a transaction", lambda: run(conn, "insert into shop.orders values (9, 'i')"), "only one database")


def only_reads():
    with open_one(url=READ_ONLY) as conn:
        assert one(conn, "select 1") == [1]
        run(conn, "create temp table own as select 2 as v")
        assert one(conn, "select v from own") == [2]
        refuse("autocommit off", lambda: conn.adbc_connection.set_autocommit(False), "autocommit")
    with open_one(read_only="true") as conn:
        assert one(conn, "select count(*) from shop.orders") == [3]
        refuse("a write with read_only", lambda: run(conn, "delete from shop.orders"), "25006")
        refuse("syntax that this engine doesn't know with read_only", lambda: run(conn, "frobnicate table shop.orders"), "25006")
        assert conn.adbc_connection.get_option("adbc.connection.readonly") == "true"


def errors():
    with open_one() as conn:
        refuse("the server's error", lambda: one(conn, "select 1,\n nope from shop.orders"), "line 2", "column 2", "nope")
        run(conn, "attach ':memory:' as x")
        refuse("its place without the catalog's name", lambda: one(conn, "select 1 from remote.shop.orders where nope = 1"), "line 1", "column 40", "nope")
        refuse("a table that isn't there", lambda: one(conn, "select 1 from remote.shop.nothing"), "nothing", "42P01")
        refuse("the name is taken", lambda: run(conn, "attach ':memory:' as remote"), "remote")
        alive(conn)


def catalogs():
    with open_one() as conn:
        names = lambda **f: [(c["catalog_name"], sorted(str(s["db_schema_name"]) for s in c["catalog_db_schemas"] or [])) for c in conn.adbc_get_objects(**f).read_all().to_pylist()]
        before = names(depth="db_schemas")
        assert [n for n, _ in before] == ["remote"] and "shop" in before[0][1], before
        run(conn, "attach ':memory:' as x", "create table x.t (d date)", "use x")
        after = [n for n in names(depth="db_schemas") if n[0] != "temp"]
        assert after == [*before, ("x", ["main"])], after
        assert names(depth="tables", catalog_filter="x") == [("x", ["main"])]
        assert conn.adbc_get_table_schema("t", catalog_filter="x", db_schema_filter="main").names == ["d"]
        # Without a catalog it is the server's, also after USE.
        assert conn.adbc_get_table_schema("orders", db_schema_filter="shop").names == conn.adbc_get_table_schema("orders", catalog_filter="remote", db_schema_filter="shop").names == ["id", "label"]
        with conn.cursor() as cur:
            assert cur.adbc_execute_schema("select d from t").names == ["d"]
            assert cur.adbc_execute_schema("select label from remote.shop.orders").names == ["label"]


def cancelled():
    with open_one() as conn:
        run(conn, "create temp table own as select 1 as v")
        there = cancel_running(conn, LONG, 0.7)
        here = cancel_running(conn, f"{LONG}, own", 0.7)
        alive(conn)
        assert one(conn, "select v from own") == [1]
        return f"on the server {there}, here {here}"


def side_by_side():
    """Results of the server are read while the session does something else."""
    with open_one() as conn:
        run(conn, "create temp table own as select 1 as v")
        cur = conn.cursor()
        cur.execute("select i from range(3000000) t(i)")
        reader = cur.fetch_record_batch()
        first = reader.read_next_batch().num_rows
        assert one(conn, "select v from own") == [1]
        assert first + sum(b.num_rows for b in reader) == 3_000_000
        cur.close()
        in_threads(lambda k, i: one(conn, "select v from own" if (k + i) % 2 else "select n from here"), rounds=20)


def together():
    """The first statements that need the session come at once."""
    for _ in range(5):
        with open_one() as conn:
            in_threads(lambda k, i: run(conn, f"create temp table t{k}_{i} as select 1 as v"), rounds=1)
            assert one(conn, " union all ".join(f"select v from t{k}_0" for k in range(8))) == [1] * 8


def configured():
    with tempfile.TemporaryDirectory() as name:
        init = pathlib.Path(name) / "init.sql"
        init.write_text("create macro twice(a) as 2 * a;\n")
        with open_one(init=init) as conn:
            assert one(conn, "select twice(n) from here") == [14]
        init.write_text("attach nonsense")
        refuse("a broken init.sql", lambda: open_one(init=init), "init.sql")
    with open_one(memory=300, workers=2) as conn:
        run(conn, "create temp table own as select 1 as v")
        assert conn.adbc_connection.get_option("adbc.iceblood.memory") == "300"


FORKED = """
import os, sys
sys.argv = ["", {url!r}, {read_only!r}]
sys.path.insert(0, {here!r})
import common
common.URL = {url!r}
from common import *
a = connect()
query(a, "select n from here")
with a.cursor() as cur:
    cur.execute("create temp table own as select 1 as v")
pid = os.fork()
if pid == 0:
    with connect() as b:
        assert query(b, "select n from here").column(0).to_pylist() == [7]
    os._exit(0)
assert os.waitpid(pid, 0)[1] == 0
print("OK")
"""


def forked():
    """A child of fork can't have a session, and queries the server without one."""
    done = subprocess.run([sys.executable, "-W", "ignore", "-c", FORKED.format(url=URL, read_only=READ_ONLY, here=str(pathlib.Path(__file__).parent))], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and done.stdout.strip() == "OK", (done.returncode, done.stderr[-600:])


check("a session beside the server", session)
check("joins of its tables with tables here", joined)
check("several statements in one text", scripts)
check("the current schema", schema_chosen)
check("settings, variables and macros", settings)
check("transactions", transactions)
check("read-only", only_reads)
check("errors", errors)
check("catalogs", catalogs)
check("cancelling", cancelled)
check("several statements at a time", side_by_side)
check("sessions that start at once", together)
check("options of the engine", configured)
if hasattr(os, "fork"):
    check("a fork", forked)
finish()
