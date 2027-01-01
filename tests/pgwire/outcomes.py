#!/usr/bin/env python3
"""What a client hears about a change that was cancelled, or whose engine was lost: never that it failed if it may be there.

Usage: python3 tests/pgwire/outcomes.py ICEBLOOD_BINARY
"""
import os
import random
import signal
import socket
import subprocess
import sys
import time

from wire import PgServer, make_cancel_request, make_copy_data, make_copy_done, make_query, parse_data_row, parse_error_fields

failed = 0


def check(what, ok, got=""):
    global failed
    if not ok:
        failed += 1
    print(("ok    " if ok else "WRONG ") + what + ("" if ok else f": {str(got)[:500]}"), flush=True)


def error(msgs):
    e = next((parse_error_fields(b) for t, b in msgs if t == b"E"), None)
    return e and (e["C"], e["M"])


def count(srv, where):
    with srv.connect() as c:
        return int(next(parse_data_row(b)[0] for t, b in c.query(f"SELECT count(*) FROM t WHERE {where}") if t == b"D"))


def cancel(srv, c):
    with socket.create_connection(("127.0.0.1", srv.pg_port), timeout=10) as k:
        k.sendall(make_cancel_request(c.pid, c.secret))
        k.recv(1)


def engines(srv):
    return [int(p) for p in subprocess.run(["pgrep", "-P", str(srv.proc.pid)], capture_output=True, text=True).stdout.split()]


def races(srv):
    """Cancels around the end of an INSERT, and of a COPY, which is a transaction of its own."""
    rnd = random.Random(1)
    c = srv.connect()
    c.settimeout(60)
    took = []
    for _ in range(5):
        began = time.time()
        c.query("INSERT INTO t VALUES (-1)")
        took.append(time.time() - began)
    usual = sorted(took)[2]
    silent, hedged, lost = [], 0, []
    for i in range(300):
        c.sendall(make_query(f"INSERT INTO t VALUES ({i})"))
        time.sleep(rnd.uniform(0.2, 1.4) * usual)
        cancel(srv, c)
        got = error(c.read_until_rfq())
        there = count(srv, f"i = {i}") == 1
        if got is None and not there:
            lost.append(i)
        if got is not None and "may have made its change" in got[1] and got[0] == "57014":
            hedged += 1
        elif got is not None and there:
            silent.append(got)
    check("a cancelled INSERT whose row is there says that it may be", not silent, (len(silent), silent[:2]))
    check("some were cancelled that late", hedged > 0, hedged)
    check("one that succeeded is there", not lost, lost)
    wrong = []
    for i in range(1000, 1100):
        c.sendall(make_query("COPY t FROM STDIN"))
        while c.read_msg()[0] != b"G":
            pass
        c.sendall(make_copy_data(b"%d\n" % i) + make_copy_done())
        time.sleep(rnd.uniform(0, 1.5) * usual)
        cancel(srv, c)
        got = error(c.read_until_rfq())
        if (got is None) != (count(srv, f"i = {i}") == 1) or got is not None and got[0] == "57014" and "may have" in got[1]:
            wrong.append((i, got))
    check("a cancelled COPY has changed nothing, and says no more than that", not wrong, wrong[:3])
    c.close()


def cut(srv, statement, how, before=()):
    """What a client hears of `statement` if `how` happens while it runs."""
    c = srv.connect()
    c.settimeout(60)
    for q in before:
        c.query(q)
    c.sendall(make_query(statement))
    time.sleep(1)
    if how == "cancel":
        cancel(srv, c)
    else:
        for p in engines(srv):
            try:
                os.kill(p, signal.SIGKILL)
            except ProcessLookupError:
                pass
    got = error(c.read_until_rfq())
    c.close()
    return got


def main():
    binary = os.path.abspath(sys.argv[1])
    endless = "SELECT i FROM range(0, 4000000000) r(i)"
    with PgServer(binary, token=None, tls=False) as srv:
        with srv.connect() as c:
            c.query("CREATE TABLE t (i BIGINT)")
        races(srv)
        got = cut(srv, f"INSERT INTO t {endless}", "kill")
        check("a lost engine leaves the outcome of a change unknown", got is not None and got[0] == "08007", got)
        got = cut(srv, f"{endless} WHERE i < 0", "kill")
        check("but not that of a query", got is not None and got[0] == "XX000", got)
        got = cut(srv, f"INSERT INTO t {endless}", "kill", ["BEGIN"])
        check("nor that of a change in a transaction, which is rolled back", got is not None and got[0] in ("XX000", "25P02"), got)
        got = cut(srv, f"{endless} WHERE i < 0", "cancel")
        check("a cancelled query has changed nothing", got is not None and got[0] == "57014" and "may have" not in got[1], got)
        got = cut(srv, f"INSERT INTO t {endless}", "cancel", ["BEGIN"])
        check("nor has a change in a transaction", got is not None and got[0] == "57014" and "may have" not in got[1], got)
        for name, notice in (("one", ""), ("one that has raised a notice", "RAISE NOTICE 'begun'; ")):
            block = f"DO $$ BEGIN {notice}INSERT INTO t VALUES (5000); INSERT INTO t {endless}; END $$"
            there = count(srv, "i = 5000")
            got = cut(srv, block, "cancel")
            check(f"a cancelled DO block, {name}, may have made some of its changes", count(srv, "i = 5000") == there + 1 and got is not None and got[0] == "57014" and "may have made its change" in got[1], got)
            got = cut(srv, block, "cancel", ["BEGIN"])
            check(f"but not in a transaction ({name})", count(srv, "i = 5000") == there + 1 and got is not None and got[0] == "57014" and "may have" not in got[1], got)
    print("outcomes.py: " + ("ALL PASSED" if failed == 0 else f"{failed} WRONG"))
    sys.exit(failed != 0)


if __name__ == "__main__":
    main()
