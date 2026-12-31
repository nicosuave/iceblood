"""Checks of the ADBC driver with the engine in this process (no uri option)."""
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import threading
import time

import adbc_driver_manager.dbapi as dbapi
import pyarrow as pa
import pyarrow.parquet as pq

from common import LIB, cancel_running, check, finish, query, refuse

LONG = "select sum(a.i + b.i) from range(5000000) a(i), range(1000) b(i)"
LINUX = sys.platform == "linux"


def connect(autocommit=True, **options):
    options = {f"adbc.iceblood.{k}": str(v) for k, v in {"init": "none", **options}.items()}
    return dbapi.connect(driver=LIB, db_kwargs=options, autocommit=autocommit)


def run(conn, *statements):
    with conn.cursor() as cur:
        for s in statements:
            cur.execute(s)


def one(conn, sql, *values):
    return query(conn, sql, list(values) or None).column(0).to_pylist()


def apart(name, script, *arguments):
    """Checks in a process of its own, which prints OK if all is well."""
    def f():
        head = f"import os, sys\nsys.path.insert(0, {str(pathlib.Path(__file__).parent)!r})\nsys.argv = sys.argv[:1]\nfrom check_inside import *\n"
        done = subprocess.run([sys.executable, "-W", "ignore", "-c", head + script.format(*arguments)], capture_output=True, text=True, timeout=120)
        assert done.returncode == 0 and done.stdout.strip().endswith("OK"), (done.returncode, done.stdout[-500:], done.stderr[-800:])
    check(name, f)


def alone():
    """Nothing but the driver's file is needed."""
    path, os.environ["PATH"] = os.environ["PATH"], ""
    try:
        with connect() as conn:
            assert one(conn, "select 42") == [42]
            info = conn.adbc_get_info()
            assert info["vendor_name"] == "iceblood" and info["vendor_version"] == info["driver_version"], info
    finally:
        os.environ["PATH"] = path


def session():
    with connect() as conn, conn.cursor() as cur:
        cur.execute("attach ':memory:' as x")
        assert cur.fetchall() == []
        run(conn, "use x", "create table t (n int)", "insert into t values (1), (2)", "create temp table own as select 7 as v", "set variable k = 5", "create macro twice(a) as 2 * a")
        assert one(conn, "select sum(n) from x.main.t") == [3]
        assert one(conn, "select twice(v) + getvariable('k') from own") == [19]
        run(conn, "prepare p as select $1::int + 1")
        assert one(conn, "execute p(41)") == [42]
        # The result of several statements is the last one's.
        assert one(conn, "create temp table b as select 1 as i; insert into b values (2); select sum(i) from b") == [3]
        refuse("a failure in a later statement has its place", lambda: run(conn, "select 1;\nselect nope"), "line 2", "nope")


def sessions_apart(base):
    folder = base / "shared"
    folder.mkdir()
    db = {"driver": LIB, "db_kwargs": {"adbc.iceblood.init": "none", "adbc.iceblood.folder": str(folder)}, "autocommit": True}
    with dbapi.connect(**db) as a:
        b = a.adbc_clone()
        try:
            b.adbc_connection.set_autocommit(True)
            run(a, "create table t (n int)", "insert into t values (1)", "create temp table own as select 1 as v")
            assert one(b, "select n from t") == [1]
            refuse("another connection's temporary table", lambda: one(b, "select v from own"), "own")
        finally:
            b.close()


def catalogs(base):
    folder = base / "objects"
    folder.mkdir()
    with connect(folder=folder) as conn:
        run(conn, "create table items (id bigint, name varchar)", "create view names as select name from items", "attach ':memory:' as x", "create table x.t (d date)", "create temp table own (v double)")
        found = {}
        for c in conn.adbc_get_objects().read_all().to_pylist():
            for s in c["catalog_db_schemas"]:
                for t in s["db_schema_tables"]:
                    found[c["catalog_name"], s["db_schema_name"], t["table_name"], t["table_type"]] = [(x["column_name"], x["xdbc_type_name"], x["xdbc_is_nullable"]) for x in t["table_columns"]]
        assert found == {
            ("iceberg", "main", "items", "table"): [("id", "BIGINT", "YES"), ("name", "VARCHAR", "YES")],
            ("iceberg", "main", "names", "view"): [("name", "VARCHAR", "YES")],
            ("x", "main", "t", "table"): [("d", "DATE", "YES")],
            ("temp", "main", "own", "table"): [("v", "DOUBLE", "YES")],
        }, found
        names = lambda **f: [(c["catalog_name"], [s["db_schema_name"] for s in c["catalog_db_schemas"] or []]) for c in conn.adbc_get_objects(**f).read_all().to_pylist()]
        assert names(depth="catalogs") == [("iceberg", []), ("temp", []), ("x", [])] or names(depth="catalogs") == [("iceberg", []), ("x", [])], names(depth="catalogs")
        assert names(depth="db_schemas", catalog_filter="ice%") == [("iceberg", ["main"])]
        [c] = conn.adbc_get_objects(depth="tables", catalog_filter="iceberg", table_types_filter=["view"]).read_all().to_pylist()
        assert [t["table_name"] for t in c["catalog_db_schemas"][0]["db_schema_tables"]] == ["names"]
        assert conn.adbc_get_table_schema("items").names == ["id", "name"]
        assert conn.adbc_get_table_schema("t", catalog_filter="x", db_schema_filter="main") == pa.schema([("d", pa.date32())])
        refuse("the schema of a table that isn't there", lambda: conn.adbc_get_table_schema("nope"), "nope")
        assert conn.adbc_get_table_types() == ["table", "view"]
        with conn.cursor() as cur:
            assert cur.adbc_execute_schema("select id, 1.5 as x from items").names == ["id", "x"]


def values(base):
    path = base / "sample.parquet"
    table = pa.table({"id": pa.array([10, 20, None]), "label": ["x", None, "y"], "many": [[1, 2], [], None], "deep": [{"a": 1}, None, {"a": 3}]})
    pq.write_table(table, path)
    with connect() as conn:
        assert query(conn, f"select * from '{path.as_posix()}'").to_pylist() == table.to_pylist()
        assert query(conn, "select ? + ? as n, ? as s", [19, 23, "ok"]).to_pylist() == [{"n": 42, "s": "ok"}]
        big = query(conn, "select i, i::varchar as s from range(3000000) t(i)")
        assert big.num_rows == 3_000_000 and pa.compute.sum(big["i"]).as_py() == 3_000_000 * 2_999_999 // 2 and big["s"][2_999_999].as_py() == "2999999"


def results_last():
    """A result stays readable while the connection runs other statements, and after it was closed."""
    conn = connect()
    first, second = conn.cursor(), conn.cursor()
    first.execute("select i from range(500000) t(i)")
    second.execute("select i * 2 as i from range(500000) t(i)")
    a, b = first.fetch_record_batch(), second.fetch_record_batch()
    run(conn, "create temp table other as select 1 as x")
    batch = a.read_next_batch()
    assert pa.compute.sum(b.read_all()["i"]).as_py() == 500000 * 499999
    first.close(), second.close(), conn.close()
    assert batch.column(0)[1].as_py() == 1


def transactions(base):
    folder = base / "turns"
    folder.mkdir()
    with connect(autocommit=False, folder=folder) as conn:
        # What sets a session up doesn't begin one.
        run(conn, "attach ':memory:' as x", "create table t (n int)", "insert into t values (1)")
        conn.commit()
        run(conn, "insert into t values (2)")
        assert one(conn, "select count(*) from t") == [2]
        with connect(folder=folder) as other:
            assert one(other, "select count(*) from t") == [1]
        conn.rollback()
        assert one(conn, "select count(*) from t") == [1]
        conn.rollback()
        run(conn, "insert into t values (3)")
        refuse("a statement that fails in a transaction", lambda: run(conn, "select nope from t"), "nope")
        conn.rollback()
        assert one(conn, "select count(*) from t") == [1]
        run(conn, "insert into t values (4)")
    with connect(folder=folder) as conn:
        assert one(conn, "select count(*) from t") == [1], "closing rolls back"
        run(conn, "begin", "insert into t values (5)", "commit")
        assert one(conn, "select count(*) from t") == [2]


def threads():
    """Statements of one connection queue up, those of several run side by side."""
    failed = []
    with connect() as shared:
        def work(k):
            try:
                with connect() as own:
                    for i in range(10):
                        assert one(own, f"select sum(i) + {k} from range(100000) t(i)") == [4999950000 + k]
                        assert one(shared, f"select count(*) + {k} from range(1000) t(i)") == [1000 + k]
            except Exception as e:
                failed.append(e)
        all_of = [threading.Thread(target=work, args=(k,)) for k in range(8)]
        [t.start() for t in all_of]
        [t.join() for t in all_of]
    assert not failed, failed


def cancelling():
    with connect() as conn:
        what = cancel_running(conn, LONG, 0.3)
        assert one(conn, "select 1") == [1]
        return what


def cancel_waiting():
    """A statement that waits for another one of its connection never starts."""
    with connect() as conn:
        said = {}
        def work(name, cur, sql):
            try:
                cur.execute(sql)
            except Exception as e:
                said[name] = str(e)
        a, b = conn.cursor(), conn.cursor()
        first = threading.Thread(target=work, args=("a", a, LONG))
        second = threading.Thread(target=work, args=("b", b, "create temp table made as select 1"))
        first.start(), time.sleep(0.3), second.start(), time.sleep(0.2)
        b.adbc_cancel()
        second.join(5)
        assert not second.is_alive() and first.is_alive() and "cancel" in said["b"], said
        a.adbc_cancel()
        first.join(10)
        assert not first.is_alive() and "cancel" in said["a"], said
        refuse("the cancelled statement did nothing", lambda: one(conn, "select * from made"), "no catalog", "adbc.iceblood.folder")
        a.close(), b.close()


def memory(base):
    """Running out fails the statement alone. What the program holds doesn't count."""
    temp = base / "spill"
    temp.mkdir()
    held = bytearray(os.urandom(1 << 20)) * 1500
    with connect(memory=300, temp=temp, workers=4) as conn:
        assert one(conn, "select count(*) from (select i, count(*) from range(20000000) t(i) group by i)") == [20_000_000]
        assert one(conn, "select 1") == [1]
    assert len(held) == 1500 << 20 and not list(temp.iterdir()), list(temp.iterdir())


def small_stacks():
    failed = []
    def work():
        try:
            with connect() as conn:
                deep = "(" * 150 + "1" + " + 1)" * 150
                assert one(conn, f"select {deep}") == [151]
        except Exception as e:
            failed.append(e)
    was = threading.stack_size(256 * 1024)
    try:
        t = threading.Thread(target=work)
        t.start()
        t.join()
    finally:
        threading.stack_size(was)
    assert not failed, failed


def options(base):
    refuse("a number that isn't one", lambda: connect(workers="many"), "adbc.iceblood.workers")
    refuse("queries without a process", lambda: connect(queries=2), "adbc.iceblood.queries")
    refuse("a program and no process", lambda: connect(engine="/bin/true", process="false"), "adbc.iceblood.process")
    bad = base / "bad_init.sql"
    bad.write_text("ATTACH 'nope' AS broken (TYPE nonexistent_catalog_kind);\n")
    refuse("a broken init.sql", lambda: connect(init=bad), "bad_init.sql:1", "TYPE is iceberg")
    good = base / "init.sql"
    good.write_text("CREATE MACRO twice(a) AS 2 * a;\n")
    with connect(init=good) as conn:
        assert one(conn, "select twice(21)") == [42]
    folder = base / "reads"
    folder.mkdir()
    with connect(folder=folder) as conn:
        run(conn, "create table t as select 1 as n")
    with connect(folder=folder, read_only="true") as conn:
        assert one(conn, "select n from t") == [1]
        refuse("a write to a read-only database", lambda: run(conn, "insert into t values (2)"), "read_only", "25006")


HOST = """
import resource, signal
def state():
    status = open("/proc/self/status").read()
    return resource.getrlimit(resource.RLIMIT_NOFILE), resource.getrlimit(resource.RLIMIT_DATA), dict(os.environ), [l for l in status.splitlines() if l.startswith(("SigIgn", "SigBlk", "SigCgt"))], open("/proc/self/oom_score_adj").read(), os.getcwd()
import ctypes
threading.Thread(target=int).start()
was = state()
with connect(memory=300) as conn:
    one(conn, "select count(*) from (select i, count(*) from range(5000000) t(i) group by i)")
now = state()
# glibc handles signal 33 once a process has threads that change their ids or are cancelled.
mask = lambda l: l.split()[0] + hex(int(l.split()[1], 16) & 0xffffffff)
assert was[:3] == now[:3] and list(map(mask, was[3])) == list(map(mask, now[3])) and was[4:] == now[4:], (was, now)
print("OK")
"""

FORKED = """
conn = connect()
assert one(conn, "select 1") == [1]
pid = os.fork()
if pid == 0:
    signal.alarm(60)
    refuse("a", lambda: one(conn, "select 1"), "fork")
    refuse("b", lambda: connect(), "fork")
    conn.close()
    from common import failures
    os._exit(len(failures))
assert os.waitpid(pid, 0)[1] == 0
assert one(conn, "select 2") == [2]
pid = os.fork()
if pid == 0:
    os._exit(0)
print("OK")
"""

FORKED_FIRST = """
pid = os.fork()
if pid == 0:
    with connect() as conn:
        os._exit(0 if one(conn, "select 1") == [1] else 1)
assert os.waitpid(pid, 0)[1] == 0
print("OK")
"""

TRAPPED = """
import resource
import os, tempfile
folder = tempfile.mkdtemp()
other = connect()
assert one(other, "select 1") == [1]
large = "select i, count(*) as n, max(i::varchar) as s from range(60000000) t(i) group by i"
for text in (f"select count(*) from ({{large}})", f"create table made as {{large}}", f"copy ({{large}}) to '{{folder}}/made.parquet'", f"copy ({{large}}) to '{{folder}}/parts' (format parquet, per_thread_output)"):
    conn = connect(memory=100000, folder=folder)
    assert one(conn, "select 1") == [1]
    size = int(open("/proc/self/statm").read().split()[0]) * 4096
    resource.setrlimit(resource.RLIMIT_AS, (size + (600 << 20), resource.RLIM_INFINITY))
    said = "no trap"
    try:
        one(conn, text)
    except Exception as e:
        said = str(e)
    resource.setrlimit(resource.RLIMIT_AS, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))
    assert "session is lost" in said, (text, said)
    refuse("again", lambda: one(conn, "select 1"), "session is lost")
    conn.close()
    assert one(other, "select 2") == [2]
assert not os.path.exists(f"{{folder}}/made.parquet")
with connect() as fresh:
    assert one(fresh, "select sum(i) from range(1000000) t(i)") == [499999500000]
print("OK")
"""

def leaks():
    """Files and memory come back once connections are closed."""
    count = lambda: len(os.listdir("/proc/self/fd"))
    with connect() as conn:
        one(conn, "select 1")
    before = count()
    for _ in range(50):
        with connect() as conn:
            one(conn, "select count(*) from range(100000) t(i)")
    assert count() <= before, (before, count())


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as name:
        base = pathlib.Path(name)
        check("the driver's file is enough", alone)
        check("ATTACH, USE, temporary tables, SET, macros", session)
        check("connections have sessions of their own", lambda: sessions_apart(base))
        check("GetObjects and schemas over catalogs", lambda: catalogs(base))
        check("types and parameters", lambda: values(base))
        check("results outlast statements", results_last)
        check("transactions", lambda: transactions(base))
        check("many threads", threads)
        check("cancelling", cancelling)
        check("cancelling what waits", cancel_waiting)
        check("the memory limit", lambda: memory(base))
        check("threads with small stacks", small_stacks)
        options(base)
        if LINUX:
            check("open and close", leaks)
            apart("the process's own settings stay", HOST)
            apart("a fork after the engine ran is told so", FORKED)
            apart("a fork before that works", FORKED_FIRST)
            apart("a trap ends one session", TRAPPED)
    finish()
