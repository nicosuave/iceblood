"""Checks of the ADBC driver with an engine in a process of its own (adbc.iceblood.process, or the engine's program)."""
import gc
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import threading
import time

import adbc_driver_manager
import adbc_driver_manager.dbapi as dbapi
import pyarrow as pa
import pyarrow.parquet as pq

from common import LIB, check, refuse, query, cancel_running, finish

ENGINE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "iceblood")


def local_connect(autocommit=True, **options):
    db_kwargs = {"adbc.iceblood.engine": ENGINE, **options}
    return dbapi.connect(driver=LIB, db_kwargs=db_kwargs, autocommit=autocommit)


def child_pids_of(parent_pid):
    """Direct child PIDs of `parent_pid` on Linux, with their state char."""
    found = {}
    if not os.path.isdir("/proc"):
        return found
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            stat = pathlib.Path(f"/proc/{entry}/stat").read_text()
            after = stat.rsplit(")", 1)[1].split()
            state, ppid = after[0], int(after[1])
            if ppid == parent_pid:
                found[int(entry)] = state
        except OSError:
            continue
    return found


def descendants_of(root_pid):
    """All live or zombie descendant PIDs of `root_pid` on Linux."""
    if not os.path.isdir("/proc"):
        return {}
    by_parent = {}
    states = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            stat = pathlib.Path(f"/proc/{entry}/stat").read_text()
            after = stat.rsplit(")", 1)[1].split()
            pid, state, ppid = int(entry), after[0], int(after[1])
            states[pid] = state
            by_parent.setdefault(ppid, []).append(pid)
        except OSError:
            continue
    seen = {}
    stack = list(by_parent.get(root_pid, []))
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen[pid] = states.get(pid, "?")
        stack.extend(by_parent.get(pid, []))
    return seen


def shm_entries():
    if not os.path.isdir("/dev/shm"):
        return set()
    return {name for name in os.listdir("/dev/shm") if name.startswith("iceblood-cache-")}


def wait_until(predicate, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def select_42():
    with dbapi.connect(driver=LIB, db_kwargs={"adbc.iceblood.engine": ENGINE}, autocommit=True) as conn:
        assert query(conn, "select 42 as x").to_pylist() == [{"x": 42}]


def env_binary_default():
    prev_bin = os.environ.get("ICEBLOOD_BINARY")
    prev_tok = os.environ.get("ICEBLOOD_TOKEN")
    os.environ["ICEBLOOD_BINARY"] = ENGINE
    os.environ["ICEBLOOD_TOKEN"] = "ignored-ambient-token"
    try:
        with dbapi.connect(driver=LIB, db_kwargs={"adbc.iceblood.process": "true", "adbc.iceblood.init": "none"}, autocommit=True) as conn:
            assert query(conn, "select 42 as x").to_pylist() == [{"x": 42}]
    finally:
        if prev_bin is None:
            os.environ.pop("ICEBLOOD_BINARY", None)
        else:
            os.environ["ICEBLOOD_BINARY"] = prev_bin
        if prev_tok is None:
            os.environ.pop("ICEBLOOD_TOKEN", None)
        else:
            os.environ["ICEBLOOD_TOKEN"] = prev_tok


def as_child_protocol():
    import json

    # Empty stdin must exit 2 with JSON error on stdout.
    empty = subprocess.run([ENGINE, "serve", "--as-child"], input="\n", capture_output=True, text=True, timeout=15)
    assert empty.returncode == 2, (empty.returncode, empty.stdout, empty.stderr)
    err = json.loads(empty.stdout.strip())
    assert "error" in err and err["error"], err

    # Forbidden listener flag must exit 2 with JSON error on stdout.
    bad = subprocess.run(
        [ENGINE, "serve", "--as-child", "--listen", "127.0.0.1:0"],
        input="tok\n",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert bad.returncode == 2, (bad.returncode, bad.stdout, bad.stderr)
    err2 = json.loads(bad.stdout.strip())
    assert "--listen" in err2.get("error", ""), err2


def folder_crud(base):
    folder = base / "warehouse"
    folder.mkdir()
    with local_connect(**{"adbc.iceblood.folder": str(folder), "adbc.iceblood.init": "none"}) as conn:
        with conn.cursor() as cur:
            cur.execute("create table items (id bigint, name varchar)")
            cur.execute("insert into items values (1, 'alpha'), (2, 'beta')")
        assert query(conn, "select id, name from items order by id").to_pylist() == [
            {"id": 1, "name": "alpha"},
            {"id": 2, "name": "beta"},
        ]

        # GetObjects lists the table and its columns.
        objs = conn.adbc_get_objects(depth="all").read_all()
        objs.validate(full=True)
        [catalog] = objs.to_pylist()
        tables = {
            (s["db_schema_name"], t["table_name"]): [c["column_name"] for c in t["table_columns"] or []]
            for s in catalog["catalog_db_schemas"] or []
            for t in s["db_schema_tables"] or []
        }
        assert tables == {(None, "items"): ["id", "name"]}, tables


def parquet_by_path(base):
    path = base / "sample.parquet"
    pq.write_table(pa.table({"id": [10, 20], "label": ["x", "y"]}), path)
    with local_connect(**{"adbc.iceblood.init": "none"}) as conn:
        got = query(conn, f"select id, label from '{path.as_posix()}' order by id").to_pylist()
        assert got == [{"id": 10, "label": "x"}, {"id": 20, "label": "y"}], got


def init_attach_and_broken(base):
    dl_dir = base / "dl"
    data_dir = dl_dir / "data"
    data_dir.mkdir(parents=True)
    good_init = base / "good_init.sql"
    good_init.write_text(
        f"ATTACH 'ducklake:sqlite:{(dl_dir / 'meta.sqlite').as_posix()}' AS lake (DATA_PATH '{data_dir.as_posix()}/');\n"
        "USE lake;\n"
    )
    with local_connect(**{"adbc.iceblood.init": str(good_init)}) as conn:
        with conn.cursor() as cur:
            cur.execute("create table t (v bigint)")
            cur.execute("insert into t values (7), (8)")
        assert query(conn, "select v from lake.t order by v").to_pylist() == [{"v": 7}, {"v": 8}]

    bad_init = base / "bad_init.sql"
    bad_init.write_text("ATTACH 'nope' AS broken (TYPE nonexistent_catalog_kind);\n")
    refuse(
        "broken init.sql text is in error",
        lambda: local_connect(**{"adbc.iceblood.init": str(bad_init)}),
        "bad_init.sql",
        "TYPE is iceberg",
    )


def parameters_and_concurrent(base):
    with local_connect(**{"adbc.iceblood.init": "none"}) as conn:
        assert query(conn, "select ?::bigint + ?::bigint as n, ?::varchar as s", [19, 23, "ok"]).to_pylist() == [
            {"n": 42, "s": "ok"}
        ]
        # Two statements of one connection at once.
        c1, c2 = conn.cursor(), conn.cursor()
        c1.execute("select i from range(50000) t(i)")
        c2.execute("select i * 2 as j from range(50000) t(i)")
        r1, r2 = c1.fetch_record_batch(), c2.fetch_record_batch()
        s1, s2 = 0, 0
        done1 = done2 = False
        while not (done1 and done2):
            if not done1:
                try:
                    s1 += pa.compute.sum(r1.read_next_batch().column(0)).as_py()
                except StopIteration:
                    done1 = True
            if not done2:
                try:
                    s2 += pa.compute.sum(r2.read_next_batch().column(0)).as_py()
                except StopIteration:
                    done2 = True
        c1.close()
        c2.close()
        expected = 50000 * 49999 // 2
        assert s1 == expected and s2 == expected * 2, (s1, s2)


def transactions(base):
    folder = base / "tx_warehouse"
    folder.mkdir()
    with local_connect(autocommit=False, **{"adbc.iceblood.folder": str(folder), "adbc.iceblood.init": "none"}) as conn:
        with conn.cursor() as cur:
            cur.execute("create table t (id bigint)")
            cur.execute("insert into t values (1)")
        conn.commit()
        assert query(conn, "select id from t order by id").to_pylist() == [{"id": 1}]
        with conn.cursor() as cur:
            cur.execute("insert into t values (2)")
        conn.rollback()
        assert query(conn, "select id from t order by id").to_pylist() == [{"id": 1}]


def cancel_check():
    with local_connect(**{"adbc.iceblood.init": "none"}) as conn:
        return cancel_running(conn, "select sum(a.i + b.i) from range(5000000) a(i), range(1000) b(i)", 0.3)


def read_only_and_options(base):
    folder = base / "warehouse"
    db = adbc_driver_manager.AdbcDatabase(
        driver=LIB,
        **{
            "adbc.iceblood.engine": ENGINE,
            "adbc.iceblood.folder": str(folder),
            "adbc.iceblood.init": "none",
            "adbc.iceblood.workers": "2",
            "adbc.iceblood.read_only": "true",
        },
    )
    try:
        assert db.get_option("adbc.iceblood.engine") == ENGINE
        assert db.get_option("adbc.iceblood.folder") == str(folder)
        assert db.get_option("adbc.iceblood.init") == "none"
        assert db.get_option("adbc.iceblood.workers") == "2"
        assert db.get_option_int("adbc.iceblood.workers") == 2
        assert db.get_option("adbc.iceblood.read_only") == "true"
        refuse("token can't be read back", lambda: db.get_option("adbc.iceblood.token"), "no option")
        refuse(
            "setting local option after init is INVALID_STATE",
            lambda: db.set_options(**{"adbc.iceblood.folder": str(base)}),
            "INVALID_STATE",
        )
        conn = adbc_driver_manager.AdbcConnection(db)
        try:
            with dbapi.Connection(db, conn, autocommit=True) as api_conn:
                assert query(api_conn, "select count(*) as n from items").to_pylist() == [{"n": 2}]
                refuse("read_only refuses insert", lambda: query(api_conn, "insert into items values (3, 'gamma')"), "25006")
        finally:
            conn.close()
    finally:
        db.close()


def option_conflicts():
    refuse(
        "uri with local option",
        lambda: dbapi.connect(driver=LIB, db_kwargs={"uri": "http://127.0.0.1:1", "adbc.iceblood.folder": "/tmp"}),
        "adbc.iceblood.folder",
    )
    refuse(
        "local option then uri",
        lambda: dbapi.connect(driver=LIB, db_kwargs={"adbc.iceblood.read_only": "false", "uri": "http://127.0.0.1:1"}),
        "adbc.iceblood.read_only",
    )
    refuse(
        "token without uri",
        lambda: dbapi.connect(driver=LIB, db_kwargs={"adbc.iceblood.token": "secret"}),
        "adbc.iceblood.token",
    )
    refuse(
        "ca_file without uri",
        lambda: dbapi.connect(driver=LIB, db_kwargs={"adbc.iceblood.ca_file": "/tmp/ca.pem"}),
        "adbc.iceblood.ca_file",
    )
    refuse(
        "missing program",
        lambda: dbapi.connect(driver=LIB, db_kwargs={"adbc.iceblood.engine": "/no/such/iceblood-binary-xyz"}),
        "adbc.iceblood.engine",
    )
    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as f:
        f.write("#!/bin/sh\nexit 7\n")
        fake = f.name
    try:
        os.chmod(fake, 0o755)
        refuse(
            "program that isn't iceblood",
            lambda: dbapi.connect(driver=LIB, db_kwargs={"adbc.iceblood.engine": fake}),
            "older",
            "7",
        )
    finally:
        os.unlink(fake)


def two_databases(base):
    f1, f2 = base / "db1", base / "db2"
    f1.mkdir()
    f2.mkdir()
    c1 = local_connect(**{"adbc.iceblood.folder": str(f1), "adbc.iceblood.init": "none"})
    c2 = local_connect(**{"adbc.iceblood.folder": str(f2), "adbc.iceblood.init": "none"})
    try:
        with c1.cursor() as cur:
            cur.execute("create table t (v bigint)")
            cur.execute("insert into t values (100)")
        with c2.cursor() as cur:
            cur.execute("create table t (v bigint)")
            cur.execute("insert into t values (200)")
        assert query(c1, "select v from t").to_pylist() == [{"v": 100}]
        assert query(c2, "select v from t").to_pylist() == [{"v": 200}]
    finally:
        c2.close()
        c1.close()


def cleanup_on_release(base):
    temp_dir = base / "release_temp"
    temp_dir.mkdir()
    before_children = set(child_pids_of(os.getpid()))
    before_shm = shm_entries()

    conn = local_connect(**{"adbc.iceblood.init": "none", "adbc.iceblood.temp": str(temp_dir)})
    assert query(conn, "select 1 as x").to_pylist() == [{"x": 1}]
    new_children = set(child_pids_of(os.getpid())) - before_children
    tracked = set(new_children)
    for pid in new_children:
        tracked.update(descendants_of(pid))
    conn.close()

    def gone():
        if any(os.path.exists(f"/proc/{p}") for p in tracked):
            return False
        if list(temp_dir.iterdir()):
            return False
        if shm_entries() - before_shm:
            return False
        return True

    if os.path.isdir("/proc"):
        assert new_children, "expected a child process"
        assert wait_until(gone, timeout=6.0), (
            [p for p in tracked if os.path.exists(f"/proc/{p}")],
            list(temp_dir.iterdir()),
            shm_entries() - before_shm,
        )
    else:
        assert wait_until(lambda: not list(temp_dir.iterdir()), timeout=6.0), list(temp_dir.iterdir())


def cleanup_after_host_sigkill(base):
    temp_dir = base / "sigkill_temp"
    temp_dir.mkdir()
    before_shm = shm_entries()
    helper = (
        "import sys, adbc_driver_manager.dbapi as dbapi\n"
        f"conn = dbapi.connect(driver={LIB!r}, db_kwargs={{'adbc.iceblood.engine': {ENGINE!r}, 'adbc.iceblood.init': 'none', 'adbc.iceblood.temp': {str(temp_dir)!r}}}, autocommit=True)\n"
        "cur = conn.cursor()\n"
        "cur.execute('select 1')\n"
        "cur.fetchall()\n"
        "print('READY', flush=True)\n"
        "cur.execute('select sum(a.i + b.i) from range(5000000) a(i), range(1000) b(i)')\n"
        "cur.fetchall()\n"
    )
    proc = subprocess.Popen([sys.executable, "-c", helper], stdout=subprocess.PIPE, text=True)
    line = proc.stdout.readline().strip()
    assert line == "READY", f"unexpected output: {line!r}"
    time.sleep(0.3)
    tracked = set(descendants_of(proc.pid))
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait(timeout=10)

    def still_alive(pid):
        try:
            stat = pathlib.Path(f"/proc/{pid}/stat").read_text()
            after = stat.rsplit(")", 1)[1].split()
            state, ppid = after[0], int(after[1])
            # In a container without --init, PID 1 does not reap orphaned zombies.
            return not (state == "Z" and ppid == 1)
        except OSError:
            return False

    def gone():
        if any(still_alive(p) for p in tracked):
            return False
        if list(temp_dir.iterdir()):
            return False
        if shm_entries() - before_shm:
            return False
        return True

    assert wait_until(gone, timeout=8.0), (
        [p for p in tracked if still_alive(p)],
        list(temp_dir.iterdir()),
        shm_entries() - before_shm,
    )


def fork_safety():
    if not hasattr(os, "fork"):
        return "skipped (no fork)"
    script = f"""
import os, sys, adbc_driver_manager.dbapi as dbapi
opts = {{"adbc.iceblood.engine": {ENGINE!r}, "adbc.iceblood.init": "none"}}
conn = dbapi.connect(driver={LIB!r}, db_kwargs=opts, autocommit=True)
try:
    with conn.cursor() as cur:
        cur.execute("select 1 as x")
        assert cur.fetchall() == [(1,)]
    pid = os.fork()
    if pid == 0:
        code = 0
        try:
            conn.close()
            with dbapi.connect(driver={LIB!r}, db_kwargs=opts, autocommit=True) as child_conn:
                with child_conn.cursor() as cur:
                    cur.execute("select 99 as x")
                    assert cur.fetchall() == [(99,)]
        except Exception as e:
            print(f"fork child error: {{e}}", file=sys.stderr, flush=True)
            code = 1
        os._exit(code)
    _, status = os.waitpid(pid, 0)
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0, status
    with conn.cursor() as cur:
        cur.execute("select 42 as x")
        assert cur.fetchall() == [(42,)]
    with conn.adbc_clone() as conn2:
        with conn2.cursor() as cur:
            cur.execute("select 7 as y")
            assert cur.fetchall() == [(7,)]
finally:
    conn.close()
"""
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, (done.returncode, done.stdout, done.stderr)


def engine_sigkill_fails_cleanly():
    if not os.path.isdir("/proc"):
        return "skipped (no /proc)"
    before_children = set(child_pids_of(os.getpid()))
    conn = local_connect(**{"adbc.iceblood.init": "none"})
    try:
        assert query(conn, "select 1 as x").to_pylist() == [{"x": 1}]
        new_children = set(child_pids_of(os.getpid())) - before_children
        assert len(new_children) == 1, new_children
        [engine_pid] = list(new_children)
        os.kill(engine_pid, signal.SIGKILL)
        # Wait briefly so the kernel terminates it before we query.
        time.sleep(0.1)
        refuse("statement after engine SIGKILL", lambda: query(conn, "select 1"), "08006", "local engine ended")
        # No automatic restart.
        refuse("second statement still fails", lambda: query(conn, "select 2"), "08006", "local engine ended")
    finally:
        conn.close()
    # Host is alive and can still open a fresh local database.
    with local_connect(**{"adbc.iceblood.init": "none"}) as fresh:
        assert query(fresh, "select 123 as x").to_pylist() == [{"x": 123}]


def commit_lost_with_engine(base):
    """An engine that dies after it was sent a commit leaves the outcome unknown, which 08006 wouldn't say."""
    if not os.path.isdir("/proc"):
        return "skipped (no /proc)"
    folder = base / "lost_commit"
    folder.mkdir()
    before = set(child_pids_of(os.getpid()))
    conn = local_connect(autocommit=False, **{"adbc.iceblood.folder": str(folder), "adbc.iceblood.init": "none"})
    [front] = set(child_pids_of(os.getpid())) - before
    try:
        with conn.cursor() as cur:
            cur.execute("create table t (v bigint)")
        os.kill(front, signal.SIGSTOP)
        threading.Timer(0.5, os.kill, (front, signal.SIGKILL)).start()
        refuse("commit during which the engine is killed", conn.commit, "08007", "outcome unknown", "local engine ended")
    finally:
        conn.close()


def fifty_opens_descriptors():
    if not os.path.isdir("/proc/self/fd"):
        return "skipped (no /proc/self/fd)"

    def once():
        with local_connect(**{"adbc.iceblood.init": "none", "adbc.iceblood.queries": "2", "adbc.iceblood.workers": "1"}) as c:
            assert query(c, "select 1 as x").to_pylist() == [{"x": 1}]

    for _ in range(3):
        once()
    gc.collect()
    before = len(os.listdir("/proc/self/fd"))
    for _ in range(50):
        once()
    gc.collect()
    after = len(os.listdir("/proc/self/fd"))
    text = f"{before} to {after} descriptors"
    assert after <= before + 2, text
    return text


with tempfile.TemporaryDirectory() as tmp:
    root = pathlib.Path(tmp)
    check("select 42 with only engine option", select_42)
    check("ICEBLOOD_BINARY default and ambient ICEBLOOD_TOKEN ignored", env_binary_default)
    check("--as-child protocol checks", as_child_protocol)
    check("folder create/insert/select and GetObjects", lambda: folder_crud(root))
    check("Parquet file by path", lambda: parquet_by_path(root))
    check("init.sql ATTACH and broken init.sql", lambda: init_attach_and_broken(root))
    check("parameters and two concurrent statements", lambda: parameters_and_concurrent(root))
    check("transactions commit and rollback", lambda: transactions(root))
    check("cancel", cancel_check)
    check("read_only, GetOption, and SetOption after init", lambda: read_only_and_options(root))
    option_conflicts()
    check("two databases at once", lambda: two_databases(root))
    check("release cleans up process, zombie, temp, and /dev/shm", lambda: cleanup_on_release(root))
    check("host SIGKILL during query cleans up", lambda: cleanup_after_host_sigkill(root))
    check("fork safety", fork_safety)
    check("SIGKILL of engine fails with 08006 and host lives", engine_sigkill_fails_cleanly)
    check("lost commit keeps 08007", lambda: commit_lost_with_engine(root))
    check("50 opens and closes keep descriptors level", fifty_opens_descriptors)

finish()
