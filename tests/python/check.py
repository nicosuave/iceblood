"""check.py ICEBLOOD: the Python package over that binary, from the sources in python/. About 20 seconds.

With `--installed` it checks the installed package and the engine in it instead.
"""

import datetime
import decimal
import faulthandler
import multiprocessing
import os
import pathlib
import platform
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
import warnings

if sys.argv[1] == "--installed":
    os.environ.pop("ICEBLOOD_BINARY", None)
else:
    os.environ["ICEBLOOD_BINARY"] = os.path.abspath(sys.argv[1])
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "python/src"))

import pyarrow as pa

import iceblood

UNIX = os.name != "nt"
LIMIT = 120  # seconds for one check
LONG = "SELECT count(*) FROM range(3000000) a(i), range(3000000) b(j) WHERE (i * j) % 7 = 3"


def connect(**options):
    return iceblood.connect(**{"init": False, **options})


def raises(kind, work, text="", state=None):
    try:
        work()
    except kind as e:
        assert text in str(e), str(e)
        assert state is None or e.sqlstate == state, e.sqlstate
        return e
    raise AssertionError(f"no {kind.__name__}")


def ends(process, seconds=10):
    """Whether a process that may not be a child has ended."""
    for _ in range(seconds * 20):
        try:
            os.kill(process, 0)
        except OSError:
            return True
        # One that waits for its parent to look at it has ended too.
        stat = pathlib.Path(f"/proc/{process}/stat")
        try:
            if stat.exists() and stat.read_text().rsplit(")", 1)[1].split()[0] == "Z":
                return True
        except OSError:
            return True
        time.sleep(0.05)
    return False


def check_types():
    moment = datetime.datetime(2024, 2, 29, 12, 30, 1, 5)
    with connect() as c:
        row = c.sql(
            "SELECT true, 1::tinyint, 2::ubigint, 3::hugeint, 1.25::decimal(5, 2), 1.5::float, 'é', '\\x01\\xff'::blob, date '2024-02-29',"
            " timestamp '2024-02-29 12:30:01.000005', timestamptz '2024-02-29 12:30:01.000005+00', time '12:00:00',"
            " '6ccd780c-baba-1026-9564-5b8c656024db'::uuid, [1, null], {'a': 1, 'b': ['x']}, map {'k': 2}, null"
        ).fetchone()
        utc = moment.replace(tzinfo=datetime.timezone.utc)
        want = (True, 1, 2, 3, decimal.Decimal("1.25"), 1.5, "é", b"\x01\xff", moment.date(), moment, utc, datetime.time(12))
        assert row[:12] == want, row
        assert row[12:] == (uuid.UUID("6ccd780c-baba-1026-9564-5b8c656024db"), [1, None], {"a": 1, "b": ["x"]}, [("k", 2)], None), row
        assert type(row[3]) is int
        # Of the length of several batches, with nulls.
        t = c.sql("SELECT i, CASE WHEN i % 3 = 0 THEN 'v' || i END AS s, i % 2 = 0 AS b FROM range(200001) r(i)").arrow()
        t.validate(full=True)
        assert t.column("i").to_pylist() == list(range(200001))
        assert t.column("s").to_pylist() == [f"v{i}" if i % 3 == 0 else None for i in range(200001)]
        assert t.column("b").to_pylist() == [i % 2 == 0 for i in range(200001)]
        most = (1 << 127) - 1
        assert c.sql(f"SELECT {most}::hugeint AS h, [{most}::hugeint] AS l").fetchall() == [(most, [most])]
        raises(iceblood.DataError, lambda: c.sql("SELECT 99999999999999999999999999999999999999::decimal(38, 0) + 1 AS d"), "38 digits", "22003")
        # What Python's classes can't hold.
        first, last = datetime.datetime.min, datetime.datetime.max
        row = c.sql(
            "SELECT 'infinity'::date, '-infinity'::date, 'infinity'::timestamp, '-infinity'::timestamptz, 'infinity'::timestamp_s, '0044-03-15 (BC)'::date,"
            " '10000-01-01 01:02:03.0405'::timestamp, '10000-02-29'::timestamptz, ['infinity'::timestamp, null, '2024-02-29 12:30:01.000005'],"
            " {'a': '10000-12-31'::date, 'b': 'x'}, map {'infinity'::date: 1}, null::date, '24:00:00'::time"
        ).fetchone()
        assert row[:8] == (last.date(), first.date(), last, first, last, "0044-03-15 (BC)", "10000-01-01 01:02:03.0405", "10000-02-29 00:00:00+00"), row
        assert row[8:] == ([last, None, moment], {"a": "10000-12-31", "b": "x"}, [(last.date(), 1)], None, "24:00:00"), row
        assert c.sql("SELECT row(1, 'a'), [row(1, {'b': row(null)})], {}").fetchone() == ((1, "a"), [(1, {"b": (None,)})], {}), "tuples"
        assert c.sql(f"SELECT {(1 << 128) - 1}::uhugeint, null::uhugeint").fetchone() == ((1 << 128) - 1, None), "UHUGEINT"


def check_parameters():
    moment = datetime.datetime(2024, 1, 1, 5)
    with connect() as c:
        for v in [1, -(1 << 63), 1.5, None, "it's", "", True, decimal.Decimal("-1.25"), moment.date(), moment, moment.replace(tzinfo=datetime.timezone.utc)]:
            assert c.sql("SELECT ?", [v]).fetchone() == (v,), v
        assert c.sql("SELECT ?, ?", (1 << 70, decimal.Decimal("1E+3"))).fetchone() == (1 << 70, 1000)
        assert c.sql("SELECT $2 - $1", [1, 5]).fetchone() == (4,)
        # Of a script, the last statement has them.
        assert c.sql("CREATE TEMP TABLE p (n INT); INSERT INTO p VALUES (1), (2); SELECT * FROM p WHERE n > ?", [1]).fetchall() == [(2,)]
        raises(iceblood.ProgrammingError, lambda: c.sql("SELECT ?"), state="42P02")
        raises(iceblood.ProgrammingError, lambda: c.sql("SELECT 1", [1]), state="08P01")
        raises(iceblood.DataError, lambda: c.sql("SELECT ?", [1 << 200]), "38 digits")
        raises(iceblood.DataError, lambda: c.sql("SELECT ?", [object()]))
        for v in [b"x", [1], {"a": 1}, datetime.time(1), datetime.timedelta(1)]:
            raises(iceblood.NotSupportedError, lambda: c.sql("SELECT ?", [v]), "parameter 1")
        raises(iceblood.NotSupportedError, lambda: c.sql("SELECT $a", {"a": 1}))
        assert c.sql("SELECT 1").fetchall() == [(1,)]


def check_errors():
    with connect() as c:
        e = raises(iceblood.ProgrammingError, lambda: c.sql("SELECT 1;\nSELECT nope"), "there is no column nope")
        assert (e.line, e.column, e.sqlstate) == (2, 8, "42000"), (e.line, e.column)
        raises(iceblood.ProgrammingError, lambda: c.sql("SELECT 'open"))
        raises(iceblood.DataError, lambda: c.sql("SELECT 'x'::int"))
        raises(iceblood.Error, lambda: c.sql("SELECT * FROM '/nowhere/x.parquet'"))
        assert c.sql("").fetchall() == [] and c.sql("-- nothing").description is None
        assert c.sql("SELECT 5").fetchone() == (5,)
    assert c.closed
    raises(iceblood.InterfaceError, lambda: c.sql("SELECT 1"), "closed")
    c.close()
    with tempfile.TemporaryDirectory() as d:
        bad = pathlib.Path(d, "init.sql")
        bad.write_text("ATTACH nonsense")
        raises(iceblood.Error, lambda: iceblood.connect(init=bad))
    raises(iceblood.InterfaceError, lambda: subprocess_with(ICEBLOOD_BINARY="/nowhere/iceblood"), "can't start")
    raises(iceblood.Error, lambda: connect(workers="many"), "--workers needs a number")


def subprocess_with(**env):
    before = dict(os.environ)
    os.environ.update(env)
    try:
        return connect()
    finally:
        os.environ.clear()
        os.environ.update(before)


def check_reading():
    with connect() as c:
        r = c.sql("SELECT i FROM range(10) r(i)")
        assert "10 rows" in repr(r) and "10 rows" in repr(r)
        assert r.fetchone() == (0,) and r.fetchmany(3) == [(1,), (2,), (3,)] and next(r) == (4,)
        assert r.rowcount == 10 and r.columns == ["i"] and r.types == ["BIGINT"]
        assert r.fetchall() == [(i,) for i in range(5, 10)] and r.fetchall() == [] and r.fetchone() is None
        # Arrow readers start where tuple reads leave off, even within a batch.
        r = c.sql("SELECT i FROM range(4) r(i)")
        assert r.fetchone() == (0,)
        assert r.arrow().column("i").to_pylist() == [1, 2, 3]
        r = c.sql("SELECT i FROM range(4) r(i)")
        assert r.fetchmany(2) == [(0,), (1,)]
        batches = r.fetch_record_batch()
        assert r.fetchone() is None
        assert batches.read_all().column("i").to_pylist() == [2, 3]
        # A result outlives the statements after it.
        many = c.sql("SELECT i FROM range(3000000) r(i)")
        assert many.fetchone() == (0,)
        assert c.sql("SELECT 7").fetchall() == [(7,)]
        assert sum(1 for _ in many) == 2999999
        # One that nobody can read any more is cancelled.
        big = c.sql("SELECT i FROM range(100000000) r(i)")
        big.fetchone()
        del big
        t = time.time()
        assert c.sql("SELECT 8").fetchall() == [(8,)] and time.time() - t < 5
        r = c.sql("SELECT i FROM range(300000) r(i)")
        assert sum(b.num_rows for b in r.fetch_record_batch()) == 300000
        raises(iceblood.InterfaceError, r.arrow, "read already")
        assert c.sql("SELECT * FROM range(0)").arrow().num_rows == 0
        twice = c.sql("SELECT 1 AS x, 2 AS x")
        assert twice.fetchall() == [(1, 2)]


def check_on_disk():
    """A result larger than the memory limit comes in pieces, in order."""
    with connect(memory=300, workers=2) as c:
        r = c.sql("SELECT (i * 7919) % 4000000 AS k, 'row ' || i AS s, [i] AS l, i::decimal(12, 2) AS d FROM range(4000000) r(i) ORDER BY k")
        at = 0
        for b in r.fetch_record_batch():
            assert b.column(0).to_pylist() == list(range(at, at + b.num_rows))
            at += b.num_rows
        assert at == 4000000


def check_frames():
    try:
        import pandas
        import polars
    except ImportError:
        print("  without pandas or Polars")
        return
    with connect() as c:
        q = "SELECT i, sum(i) OVER () AS s, i / 4 AS f, (i / 4)::decimal(9, 2) AS d, date '2024-01-01' + i::int AS day FROM range(4) r(i)"
        df = c.sql(q).df()
        assert [str(t) for t in df.dtypes[:4]] == ["int64", "float64", "float64", "float64"], df.dtypes
        assert str(df.dtypes["day"]).startswith("datetime64") and df["s"].tolist() == [6.0] * 4
        assert c.sql(q).pl()["d"].to_list() == [decimal.Decimal(n) for n in ("0.00", "0.25", "0.50", "0.75")]
        assert polars.DataFrame(c.sql(q)).height == 4
        for data in [df, polars.DataFrame({"i": [1, 2]}), pa.table({"i": [1, 2]}), pa.table({"i": [1, 2]}).to_reader(), {"i": [1, 2]}, c.sql("SELECT i FROM range(5) r(i)")]:
            c.register('my "rows"', data)
            n = c.sql('SELECT count(*), sum(i) FROM "my ""rows"""').fetchone()
            assert n[0] in (2, 4, 5) and n[1] in (3, 6, 10), n
        assert len(os.listdir(c._folder)) == 1
        c.unregister('my "rows"')
        raises(iceblood.ProgrammingError, lambda: c.sql('SELECT * FROM "my ""rows"""'))
        raises(iceblood.InterfaceError, lambda: c.register("x", 5))
        with warnings.catch_warnings():
            # Pandas says that it has only been tested with SQLAlchemy.
            warnings.simplefilter("ignore")
            assert pandas.read_sql("SELECT 1 AS one", c)["one"].tolist() == [1]
        assert polars.read_database("SELECT 1 AS one", c.cursor())["one"].to_list() == [1]
        folder = c._folder
        assert os.path.exists(folder)
    assert not os.path.exists(folder)


def check_tables():
    with tempfile.TemporaryDirectory() as d, connect(folder=d) as c, connect(folder=pathlib.Path(d)) as other:
        c.sql("CREATE TABLE shop.orders (id BIGINT, total DECIMAL(9, 2))")
        cur = c.cursor()
        assert cur.execute("INSERT INTO shop.orders VALUES (?, ?)", [1, decimal.Decimal("9.50")]).rowcount == 1
        c.register("more", {"id": [2, 3], "total": [1.0, 2.0]})
        assert cur.execute("INSERT INTO shop.orders SELECT * FROM more").rowcount == 2 and cur.description is None
        count = lambda x: x.sql("SELECT count(*) FROM shop.orders").fetchone()[0]
        assert count(other) == 3
        try:
            with c.transaction():
                c.sql("DELETE FROM shop.orders WHERE id = 1")
                assert c.in_transaction and count(c) == 2 and count(other) == 3
                raise KeyError
        except KeyError:
            pass
        assert not c.in_transaction and count(c) == 3
        with c.transaction():
            c.sql("DELETE FROM shop.orders WHERE id = 1")
        assert count(c) == count(other) == 2
        c.sql("BEGIN; DELETE FROM shop.orders")
        assert c.in_transaction
        c.rollback()
        c.rollback()
        c.commit()
        assert count(c) == 2
        # Closing rolls back.
        c.begin().sql("DELETE FROM shop.orders")
        c.close()
        assert count(other) == 2


def check_attach():
    """The session keeps what ATTACH and CREATE SECRET say."""
    with connect() as c:
        raises(iceblood.Error, lambda: c.sql("SELECT * FROM lake.a.b"))
        c.sql("CREATE SECRET s (TYPE iceberg, TOKEN 'x')")
        c.sql("ATTACH '' AS lake (TYPE iceberg, URI 'http://127.0.0.1:9/', SECRET s)")
        raises(iceblood.OperationalError, lambda: c.sql("SELECT * FROM lake.a.b"))


def check_pipe_input_limits():
    """No payload or EOF should be necessary to reject an impossible frame."""
    from iceblood.engine import Engine
    header = (2**64 - 1).to_bytes(8, "little")
    for raw in (header, (2).to_bytes(8, "little") + b"{}" + header):
        engine = Engine(["--no-init"])
        try:
            engine._process.stdin.write(raw)
            assert engine._process.wait(timeout=10) == 1
            engine._errors.seek(0)
            assert b"too much input" in engine._errors.read()
        finally:
            engine.close()


def check_pipe_without_reader():
    """A broken reply cannot wait for another command, even if stdin is still open."""
    from iceblood.engine import Engine
    engine = Engine(["--no-init"])
    try:
        engine._process.stdout.close()
        engine.ask(1, "select 1")
        assert engine._process.wait(timeout=10) == 1
    finally:
        engine.close()


def check_queued_stops():
    """Both requests were sent before either stop. The second must not mask the first."""
    from iceblood.engine import Engine
    engine = Engine(["--no-init"])
    timeout = threading.Timer(10, engine._process.kill)
    timeout.start()
    try:
        engine.ask(1, LONG)
        engine.ask(2, LONG)
        engine.stop(1)
        engine.stop(2)
        for _ in range(2):
            assert engine.read_json()["error"]["sqlstate"] == "57014"
        engine.ask(3, "select 1")
        assert engine.read_json()["rows"] == 1
    finally:
        timeout.cancel()
        engine.close()


def check_interrupt():
    with connect() as c:
        for _ in range(3):
            threading.Timer(0.3, c.interrupt).start()
            t = time.time()
            raises(iceblood.InterruptedError, lambda: c.sql(LONG).fetchall(), state="57014")
            assert time.time() - t < 10
            assert c.sql("SELECT 1").fetchall() == [(1,)]
    if not UNIX:
        return
    # A signal that doesn't interrupt the main thread's system call, as one that comes just before it. Here another thread gets it.
    with connect() as c:
        threading.Timer(0.3, lambda: signal.pthread_kill(threading.get_ident(), signal.SIGINT)).start()
        t = time.time()
        raises(KeyboardInterrupt, lambda: c.sql("SELECT count(*) FROM range(300000) a(i), range(300000) b(j) WHERE (i * j) % 7 = 3").fetchall())
        assert time.time() - t < 10
    code = f"""
import os, sys, time
sys.path[:0] = {sys.path!r}
import iceblood
c = iceblood.connect(init=False)
for q in ({LONG!r}, "SELECT i FROM range(50000000) r(i)"):
    print("ready", flush=True)
    try:
        for row in c.sql(q).fetch_record_batch(): time.sleep(0.01)
        print("finished")
    except KeyboardInterrupt:
        print(c.sql("SELECT 'still ' || 'here'").fetchone()[0], flush=True)
"""
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, start_new_session=True)
    late = threading.Timer(LIMIT / 2, p.kill)
    late.start()
    for _ in range(2):
        assert p.stdout.readline() == "ready\n"
        time.sleep(0.4)
        os.killpg(p.pid, signal.SIGINT)
        assert p.stdout.readline() == "still here\n"
    assert p.wait(10) == 0
    late.cancel()


def check_crash():
    c = connect()
    c.sql("SELECT 1").fetchall()
    engine = c._engine._process.pid
    os.kill(engine, signal.SIGKILL if UNIX else signal.SIGTERM)
    raises(iceblood.OperationalError, lambda: c.sql("SELECT 1"), "the engine ended", "08006")
    assert c.closed
    raises(iceblood.InterfaceError, lambda: c.sql("SELECT 1"), "closed")
    if UNIX and platform.machine() == "x86_64":
        # What a CPU without AVX2 raises.
        c = connect()
        os.kill(c._engine._process.pid, signal.SIGILL)
        raises(iceblood.OperationalError, lambda: c.sql("SELECT 1"), "needs a CPU with AVX2", "08006")
    # The shared connection starts again.
    assert iceblood.sql("SELECT 1").fetchone() == (1,)
    iceblood.default_connection().close()
    assert iceblood.execute("SELECT 2").fetchone() == (2,)


def check_threads():
    with connect() as c:
        wrong = []

        def work(k):
            for i in range(50):
                r = c.sql("SELECT i + ? FROM range(1000) r(i)", [k * i])
                if r.fetchall() != [(k * i + j,) for j in range(1000)]:
                    wrong.append((k, i))

        threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not wrong, wrong


def forked(c, answers):
    try:
        c.sql("SELECT 1")
        answers.put("used the parent's")
    except iceblood.InterfaceError:
        answers.put(iceblood.sql("SELECT 3").fetchone()[0])
    time.sleep(4)


def check_fork():
    if "fork" not in multiprocessing.get_all_start_methods() or sys.platform == "darwin":
        return
    fork = multiprocessing.get_context("fork")
    c = connect()
    assert iceblood.sql("SELECT 2").fetchone() == (2,)
    answers = fork.Queue()
    child = fork.Process(target=forked, args=(c, answers))
    child.start()
    assert answers.get(timeout=20) == 3
    # The child has none of the engine's pipes, so this ends it.
    assert c.sql("SELECT 4").fetchone() == (4,)
    t = time.time()
    c.close()
    assert time.time() - t < 3
    child.join()
    assert child.exitcode == 0


def check_orphans():
    """Whichever way Python ends, the engine ends too."""
    if not UNIX:
        return
    for end in ("pass", "os._exit(0)", "os.kill(os.getpid(), 9)", f"threading.Thread(target=c.sql, args=({LONG!r},), daemon=True).start(); time.sleep(0.5); os._exit(0)"):
        code = f"import os, sys, threading, time; sys.path[:0] = {sys.path!r}; import iceblood; c = iceblood.connect(init=False); print(c._engine._process.pid, flush=True); {end}"
        out = subprocess.run([sys.executable, "-W", "error", "-c", code], capture_output=True, text=True, timeout=30)
        assert not out.stderr, out.stderr
        assert ends(int(out.stdout)), end


def check_log():
    """Standard output is for answers, so a log can't go there. It can stay in memory."""
    with connect() as c:
        raises(iceblood.Error, lambda: c.sql("SET logging_sink = 'stdout'"), "stdout")
        raises(iceblood.Error, lambda: c.sql("CALL enable_logging(storage = 'stdout')"), "stdout")
        c.sql("CALL enable_logging('QueryLog')")
        assert c.sql("SELECT 1").fetchall() == [(1,)]
        assert ("SELECT 1",) in c.sql("SELECT message FROM duckdb_logs").fetchall()


def check_dbapi():
    assert (iceblood.apilevel, iceblood.paramstyle) == ("2.0", "qmark")
    with connect() as c, c.cursor() as cur:
        raises(iceblood.InterfaceError, cur.fetchone)
        cur.execute("CREATE TEMP TABLE t (a INT)")
        cur.executemany("INSERT INTO t VALUES (?)", [[1], [2], [3]])
        assert cur.rowcount == 3
        cur.execute("SELECT a FROM t ORDER BY a")
        assert cur.description[0][:2] == ("a", "INTEGER") and cur.fetchone() == (1,) and cur.fetchmany() == [(2,)] and list(cur) == [(3,)]


def main():
    # A shell lets the programs that it starts with `&` ignore Ctrl-C.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    # The shared connection reads the user's startup file otherwise.
    folder = tempfile.TemporaryDirectory()
    os.environ["ICEBLOOD_INIT"] = os.path.join(folder.name, "init.sql")
    pathlib.Path(os.environ["ICEBLOOD_INIT"]).touch()
    failed = 0
    for name, check in [(n, f) for n, f in globals().items() if n.startswith("check_")]:
        t = time.time()
        faulthandler.dump_traceback_later(LIMIT, exit=True)
        try:
            check()
            print(f"ok {name[6:]}, {time.time() - t:.1f} s", flush=True)
        except Exception:
            failed += 1
            print(f"FAILED {name[6:]}", flush=True)
            traceback.print_exc()
    faulthandler.cancel_dump_traceback_later()
    folder.cleanup()
    print(f"{failed} failed" if failed else "all passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
