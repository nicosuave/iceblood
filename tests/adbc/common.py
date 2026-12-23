"""What the checks of the ADBC driver share.

ICEBLOOD_ADBC names the driver's library, and each script's first argument is the server's address.
A script prints a line for each check and exits with 1 if any failed.
"""
import os
import sys
import threading
import time

import adbc_driver_manager.dbapi as dbapi

LIB = os.path.abspath(os.environ.get("ICEBLOOD_ADBC", "libadbc_driver_iceblood.so"))
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8123"
failures = []


def connect(url=None, **options):
    return dbapi.connect(driver=LIB, db_kwargs={"uri": URL if url is None else url, **options}, autocommit=True)


def query(conn, sql, parameters=None, **options):
    """The result as a table, after pyarrow has checked every buffer of it."""
    with conn.cursor(adbc_stmt_kwargs={f"adbc.iceblood.{k}": str(v) for k, v in options.items()} or None) as cur:
        cur.execute(sql, parameters)
        table = cur.fetch_arrow_table()
    table.validate(full=True)
    return table


def report(ok, name, detail):
    print("ok  " if ok else "FAIL", name, str(detail)[:300], flush=True)
    if not ok:
        failures.append(name)


def check(name, f):
    """Passes if `f` raises nothing."""
    try:
        result = f()
    except Exception as e:
        return report(False, name, f"{type(e).__name__}: {e}")
    report(True, name, "" if result is None else result)


def refuse(name, f, *words):
    """Passes if `f` raises an error that has all of `words` in its class, text or SQLSTATE."""
    try:
        f()
    except Exception as e:
        text = f"{type(e).__name__} {e} {getattr(e, 'sqlstate', '')}"
        return report(all(w.lower() in text.lower() for w in words), name, text)
    report(False, name, "no error")


def alive(conn):
    assert query(conn, "select 42 as x, 'hi' as s").to_pylist() == [{"x": 42, "s": "hi"}]


def cancel_running(conn, sql, after):
    """Cancels `sql` from another thread `after` seconds after it starts."""
    outcome = []
    cur = conn.cursor()

    def run():
        try:
            cur.execute(sql)
            cur.fetch_arrow_table()
            outcome.append("finished")
        except Exception as e:
            outcome.append(repr(e))

    start = time.time()
    thread = threading.Thread(target=run)
    thread.start()
    time.sleep(after)
    cur.adbc_cancel()
    thread.join(20)
    # A hanging query would also hang the close, so say so first.
    assert not thread.is_alive(), "still running 20 s after the cancel"
    cur.close()
    assert "cancel" in outcome[0].lower(), outcome[0]
    return f"{time.time() - start:.2f}s"


def in_threads(f, threads=8, rounds=40):
    """Calls `f(thread, round)` from many threads at once."""
    errors = []

    def run(k):
        for i in range(rounds):
            try:
                f(k, i)
            except Exception as e:
                errors.append(repr(e)[:200])

    all_threads = [threading.Thread(target=run, args=(k,)) for k in range(threads)]
    for t in all_threads:
        t.start()
    for t in all_threads:
        t.join()
    assert not errors, (len(errors), errors[:3])


def finish():
    print(f"{len(failures)} failed: {', '.join(failures)}" if failures else "all passed")
    sys.exit(1 if failures else 0)
