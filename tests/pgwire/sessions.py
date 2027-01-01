#!/usr/bin/env python3
"""Who may sign in, what a session may do, which settings are refused, how COPY reads its rows, and what a client can hold.

Usage: python3 tests/pgwire/sessions.py ICEBLOOD_BINARY
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

from wire import PgServer, make_bind, make_cancel_request, make_copy_data, make_copy_done, make_describe, make_execute, make_msg, make_parse, make_query, make_startup, make_sync, PgConn, parse_command_tag, parse_data_row, parse_error_fields

failed = 0


def check(what, ok, got=""):
    global failed
    if not ok:
        failed += 1
    print(("ok    " if ok else "WRONG ") + what + ("" if ok else f": {str(got)[:500]}"), flush=True)


def rows(msgs):
    return [[None if v is None else v.decode() for v in parse_data_row(b)] for t, b in msgs if t == b"D"]


def error(msgs):
    return next((parse_error_fields(b).get("C") for t, b in msgs if t == b"E"), None)


def tags(msgs):
    return [parse_command_tag(b) for t, b in msgs if t == b"C"]


def copy_in(c, statement, *parts):
    c.sendall(make_query(statement))
    t, b = c.read_msg()
    if t == b"E":
        return [(t, b)] + c.read_until_rfq()
    assert t == b"G", (t, b)
    for p in parts:
        c.sendall(make_copy_data(p))
    c.sendall(make_copy_done())
    return c.read_until_rfq()


def settings(srv):
    c = srv.connect()
    for text, code in [
        ("SET search_path = other", "0A000"), ("SET search_path TO \"$user\", public", None), ("SET search_path = main, pg_catalog", None),
        ("SET no_such_setting = 1", "42704"), ("SET jit = off", None), ("SET my.own = 'x'", None), ("SET standard_conforming_strings = off", "0A000"),
        ("SET NAMES 'LATIN1'", "0A000"), ("SET NAMES 'UTF8'", None), ("SET client_encoding TO latin1", "0A000"), ("SET ROLE admin", "42501"), ("SET ROLE NONE", None),
        ("SET SESSION AUTHORIZATION admin", "42501"), ("SET server_version = '1'", "55P02"), ("SET TimeZone", "42601"), ("SET TimeZone = ", "42601"),
        ("SET TIME ZONE 'Nowhere/Else'", "22023"), ("LISTEN x", "0A000"), ("COMMIT AND CHAIN", "0A000"), ("COMMIT PREPARED 'x'", "0A000"), ("COMMIT nonsense", "42601"),
        ("BEGIN ISOLATION LEVEL SERIALIZABLE", "0A000"), ("SAVEPOINT a", "25P01"), ("SET transaction_timeout = '5s'", "0A000"), ("SET transaction_timeout = 0", None),
        ("SELECT set_config('search_path', 'other', false)", "0A000"), ("SELECT set_config('search_path', '', false)", None), ("SET DateStyle = 'ISO', 'DMY'", None),
        ("SET /* a */ TimeZone /* b */ = 'UTC' -- c", None),
    ]:
        got = error(c.query(text))
        check(text, got == code, got)
    c.query("SELECT set_config('application_name', 'here', false)")
    check("set_config sets", rows(c.query("SHOW application_name")) == [["here"]])
    c.query("RESET application_name")
    check("RESET goes back", rows(c.query("SHOW application_name")) == [[""]])
    c.query("SET TimeZone = 'America/New_York'")
    got = rows(c.query("SELECT CAST(TIMESTAMPTZ '2024-01-15 12:00:00+00' AS DATE), hour(TIMESTAMPTZ '2024-01-15 03:00:00+00'), TIMESTAMPTZ '2024-01-15 12:00:00'"))
    check("a session's zone counts in the engine", got == [["2024-01-15", "22", "2024-01-15 12:00:00-05"]], got)
    other = srv.connect()
    got = rows(other.query("SELECT hour(TIMESTAMPTZ '2024-01-15 03:00:00+00')"))
    check("and in no other session", got == [["3"]], got)
    other.close()
    c.close()
    for params, code in [([("search_path", "other")], "0A000"), ([("TimeZone", "Nowhere/Else")], "22023"), ([("options", "-c search_path=other")], "0A000")]:
        k = PgConn("127.0.0.1", srv.pg_port)
        got = error(k.startup_and_auth(password=srv.token, extra_params=params))
        check(f"startup with {params[0]}", got == code, got)
        k.close()


def transactions(srv):
    c = srv.connect()
    c.query("CREATE TABLE tx (a INT)")
    for begin in ["BEGIN READ ONLY", "BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ,\n READ  /* x */ ONLY", "START TRANSACTION READ ONLY"]:
        c.query(begin)
        got = error(c.query("INSERT INTO tx VALUES (1)"))
        check(f"{begin!r} refuses a change", got == "25006", got)
        c.query("ROLLBACK")
    for text in ["SET TRANSACTION READ ONLY", "SET transaction_read_only = on"]:
        c.query("BEGIN")
        c.query(text)
        got = [error(c.query("DELETE FROM tx"))]
        c.query("ROLLBACK")
        check(f"{text} refuses a change", got == ["25006"], got)
    c.query("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
    got = [error(c.query("INSERT INTO tx VALUES (1)")), error(copy_in(c, "COPY tx FROM STDIN", b"1\n")), error(c.query("COPY (DELETE FROM tx RETURNING a) TO STDOUT")), error(c.query("EXPLAIN ANALYZE DELETE FROM tx"))]
    check("a read-only session changes nothing", got == ["25006"] * 4, got)
    c.query("BEGIN READ WRITE")
    got = error(c.query("INSERT INTO tx VALUES (1)"))
    check("READ WRITE overrides that", got is None, got)
    c.query("COMMIT")
    c.query("SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE")
    c.query("BEGIN")
    c.query("INSERT INTO tx VALUES (2)")
    got = [error(c.query("SAVEPOINT s")), error(c.query("ROLLBACK WORK TO s"))]
    check("ROLLBACK WORK TO is refused and rolls nothing back by itself", got == [None, "0A000"], got)
    got = c.query("COMMIT")
    check("then the transaction has failed", tags(got) == ["ROLLBACK"], got)
    check("and only the committed row is there", rows(c.query("SELECT a FROM tx")) == [["1"]])
    c.close()


def count(c, table):
    return rows(c.query(f"SELECT count(*) FROM {table}"))[0][0]


def read_only_blocks(srv):
    c = srv.connect()
    other = srv.connect()
    c.query("CREATE TABLE ro (a INT)")
    off = ["SET TRANSACTION READ WRITE", "SET transaction_read_only = off", "SET LOCAL transaction_read_only = off", "SELECT set_config('transaction_read_only', 'off', false)"]
    for begin, default in [("BEGIN READ ONLY", "off"), ("BEGIN ISOLATION LEVEL READ COMMITTED READ ONLY", "off"), ("BEGIN", "on")]:
        c.query(f"SET default_transaction_read_only = {default}")
        c.query(begin)
        got = [count(c, "ro")]
        other.query("INSERT INTO ro VALUES (1)")
        got.append(count(c, "ro"))
        c.query("COMMIT")
        check(f"{begin} with default_transaction_read_only = {default} reads one snapshot", got[0] == got[1] and int(count(c, "ro")) == int(got[0]) + 1, got)
        for text in off:
            c.query(begin)
            c.query("SELECT 1")
            got = [error(c.query(text)), error(c.query("INSERT INTO ro VALUES (2)"))]
            c.query("ROLLBACK")
            check(f"{begin}, a query, {text}", got == ["25001", "25P02"], got)
    c.query("SET default_transaction_read_only = off")
    for text in off[:3]:
        c.query("BEGIN READ ONLY")
        got = [error(c.query(q)) for q in ("SHOW transaction_read_only", text, "INSERT INTO ro VALUES (3)")]
        mode = rows(c.query("SHOW transaction_read_only"))
        c.query("ROLLBACK")
        check(f"{text} before any query lets the block write, until ROLLBACK", got == [None] * 3 and mode == [["off"]] and rows(c.query("SELECT a FROM ro WHERE a = 3")) == [], (got, mode))
    c.query("BEGIN READ ONLY")
    got = error(c.query(off[3]))
    c.query("ROLLBACK")
    check("set_config is a query itself", got == "25001", got)
    c.query("BEGIN READ ONLY")
    c.sendall(make_parse("", "SELECT a FROM ro") + make_sync())
    c.read_until_rfq()
    got = error(c.query(off[1]))
    c.query("ROLLBACK")
    check("and so is one that was only parsed", got == "25001", got)
    for text in ["RESET transaction_read_only", "SET transaction_read_only TO DEFAULT"]:
        c.query("BEGIN READ ONLY")
        got = [error(c.query(text)), error(c.query("INSERT INTO ro VALUES (4)"))]
        c.query("ROLLBACK")
        check(f"{text} is refused", got == ["55P02", "25P02"], got)
    c.query("BEGIN")
    c.query("SET transaction_read_only = on")
    got = error(c.query("INSERT INTO ro VALUES (5)"))
    c.query("ROLLBACK")
    c.query("SET transaction_read_only = on")
    check("the mode ends with its block", got == "25006" and error(c.query("INSERT INTO ro VALUES (6)")) is None, got)
    check("only what was committed is there", rows(c.query("SELECT DISTINCT a FROM ro ORDER BY a")) == [["1"], ["6"]], rows(c.query("SELECT DISTINCT a FROM ro ORDER BY a")))
    c.close()
    other.close()


def read_only_sequences(srv):
    c = srv.connect()
    c.query("CREATE SEQUENCE ro_s")
    c.sendall(make_parse("ro_next", "SELECT nextval('ro_s')") + make_sync())
    c.read_until_rfq()

    def prepared():
        c.sendall(make_bind("", "ro_next") + make_execute("", 0) + make_sync())
        return c.read_until_rfq()

    moves = [(q, lambda q=q: c.query(q)) for q in (
        "SELECT nextval('ro_s')", "SELECT setval('ro_s', 500)", "WITH x AS (SELECT nextval('ro_s') AS n) SELECT n FROM x",
        "EXPLAIN ANALYZE SELECT nextval('ro_s')", "COPY (SELECT nextval('ro_s')) TO STDOUT")] + [("a statement prepared before", prepared)]
    declare = [("DECLARE", lambda: c.query("DECLARE ro_c CURSOR FOR SELECT nextval('ro_s')"))]
    wrong = []
    for before in ("BEGIN READ ONLY", "BEGIN; SET transaction_read_only = on", "BEGIN"):
        if before == "BEGIN":
            c.query("SET default_transaction_read_only = on")
        for what, run in moves + declare:
            c.query(before)
            got = error(run())
            c.query("COMMIT")
            if got != "25006":
                wrong.append((before, what, got))
    for what, run in moves:
        got = error(run())
        if got != "25006":
            wrong.append(("no block", what, got))
    check("nothing moves a sequence on in a read-only transaction", not wrong, wrong)
    c.query("BEGIN READ ONLY")
    got = error(c.query("SELECT currval('ro_s')"))
    c.query("ROLLBACK")
    check("currval only reads", got != "25006", got)
    c.query("SET default_transaction_read_only = off")
    check("and it is where it was", rows(c.query("SELECT nextval('ro_s')")) == [["1"]])
    c.query("BEGIN READ ONLY")
    c.query("SET transaction_read_only = off")
    got = rows(c.query("SELECT nextval('ro_s')"))
    c.query("SET transaction_read_only = on")
    got += rows(c.query("SELECT count(*) FROM ro"))
    last = error(c.query("SELECT nextval('ro_s')"))
    c.query("ROLLBACK")
    check("a block that became READ WRITE may, until it is READ ONLY again", got[0] == ["2"] and last == "25006", (got, last))
    c.close()


def read_only_server(binary):
    """Blocks of a server without --allow-writes, while another server changes the table."""
    with PgServer(binary, token=None, tls=False) as writer:
        w = writer.connect()
        w.query("CREATE TABLE ro (a INT)")
        w.query("INSERT INTO ro VALUES (1)")
        with PgServer(binary, token=None, tls=False, allow_writes=False, extra_args=["--folder", writer.data_dir, "--transactions", "2"]) as srv:
            c = srv.connect()
            for begin in ("BEGIN", "BEGIN READ ONLY"):
                c.query(begin)
                got = [count(c, "ro")]
                w.query("INSERT INTO ro VALUES (2)")
                got.append(count(c, "ro"))
                c.query("COMMIT")
                check(f"{begin} on a server that only reads is one snapshot", got[0] == got[1] and int(count(c, "ro")) == int(got[0]) + 1, got)
            c.query("BEGIN")
            got = [error(c.query("SET TRANSACTION READ WRITE"))]
            c.query("ROLLBACK")
            c.query("SET default_transaction_read_only = off")
            c.query("BEGIN")
            got += [error(c.query("CREATE TABLE no (a INT)")), error(c.query("ROLLBACK"))]
            check("and can't write", got == ["25006", "25006", None], got)
            held = [srv.connect() for _ in range(2)]
            for k in held:
                k.query("BEGIN")
            held[0].close()
            check("a client that leaves gives its block back", error(c.query("BEGIN")) is None)
            held[1].close()
            c.close()
        w.close()


def copies(srv):
    c = srv.connect()
    c.query("CREATE TABLE cp (a INT, b VARCHAR)")
    c.query('CREATE TABLE "od,d" ("x,y" INT, "t(" VARCHAR)')

    def loaded(statement, data, table="cp", order="ALL"):
        c.query(f"DELETE FROM {table}")
        # In parts of three bytes, so that everything is cut somewhere.
        msgs = copy_in(c, statement, *[data[i:i + 3] for i in range(0, len(data), 3)])
        return error(msgs) or rows(c.query(f"SELECT * FROM {table} ORDER BY {order}"))

    for what, statement, data, want in [
        ("text escapes", "COPY cp FROM STDIN", b"1\ta\\tb\\\\c\\x41\\101\n2\t\\N\n3\tline\\\nbreak\n\\.\nignored\n", [["1", "a\tb\\cAA"], ["2", None], ["3", "line\nbreak"]]),
        ("a backslash that isn't an escape", "COPY cp FROM STDIN", b"1\t\\q\n", [["1", "q"]]),
        ("legacy options", "COPY cp FROM stdin WITH DELIMITER AS E'\\t' NULL AS E'\\\\N'", b"1\t\\N\n", [["1", None]]),
        ("a delimiter in quotes", "COPY cp FROM STDIN (FORMAT csv)", b'1,"a,b"\n2,"say ""hi"""\n3,\n4,""\n', [["1", "a,b"], ["2", 'say "hi"'], ["3", None], ["4", ""]]),
        ("quotes within a value", "COPY cp FROM STDIN CSV", b'1,ab"c,d"ef\n', [["1", "abc,def"]]),
        ("line breaks in quotes", "COPY cp FROM STDIN CSV", b'1,"a\nb"\r\n2,x\r\n', [["1", "a\nb"], ["2", "x"]]),
        ("an escape of its own", "COPY cp FROM STDIN (FORMAT csv, ESCAPE '\\')", b'1,"a\\"b\\\\"\n', [["1", 'a"b\\']]),
        ("bytes that the server uses itself", "COPY cp FROM STDIN", b"1\t\x01\x02\x03\x04\n2\t\x03\n3\t\x044\x041\x01\n4\t\\N\n5\tit's '' \n", [["1", "\1\2\3\4"], ["2", "\3"], ["3", "\x044\x041\1"], ["4", None], ["5", "it's '' "]]),
        ("a header", "COPY cp FROM STDIN WITH CSV HEADER", b"a,b\n1,x\n", [["1", "x"]]),
        ("no last line break", "COPY cp (b, a) FROM STDIN (DELIMITER '|')", b"x|1", [["1", "x"]]),
        ("an empty line", "COPY cp FROM STDIN", b"1\ta\n\n2\tb\n", "22P04"),
        ("too few values", "COPY cp FROM STDIN", b"1\n", "22P04"), ("too many values", "COPY cp FROM STDIN", b"1\ta\tb\n", "22P04"),
        ("a trailing delimiter", "COPY cp FROM STDIN", b"1\t\n", [["1", ""]]), ("bad UTF-8", "COPY cp FROM STDIN", b"1\t\\xff\n", "22021"), ("an open quote", "COPY cp FROM STDIN CSV", b'1,"a\n', "22P04"),
        ("an unknown option", "COPY cp FROM STDIN (FORCE_NULL (b))", b"", "0A000"), ("WHERE", "COPY cp FROM STDIN WHERE a > 1", b"", "0A000"), ("a file", "COPY cp FROM '/etc/passwd'", b"", "42501"),
        ("a program", "COPY cp FROM PROGRAM 'id'", b"", "42501"), ("another encoding", "COPY cp FROM STDIN (ENCODING 'latin1')", b"", "0A000"),
    ]:
        got = loaded(statement, data)
        check(f"COPY: {what}", got == want, got)
    got = loaded('COPY "od,d" ("t(", "x,y") FROM STDIN CSV', b"v,7\n", '"od,d"')
    check("COPY: names in quotes", got == [["7", "v"]], got)
    c.query("DELETE FROM cp")
    c.query("INSERT INTO cp VALUES (1, ''), (2, NULL), (3, 'q\"t'), (4, '\\.')")
    msgs = c.query("COPY (SELECT * FROM cp ORDER BY a) TO STDOUT (FORMAT csv, HEADER)")
    got = b"".join(b for t, b in msgs if t == b"d")
    check("COPY TO: NULL and empty texts differ", got == b'a,b\n1,""\n2,\n3,"q""t"\n4,"\\."\n', got)
    n = 600_000
    data = b"".join(b"%d\tvalue %d\n" % (i, i) for i in range(n))
    c.query("DELETE FROM cp")
    began = time.time()
    msgs = copy_in(c, "COPY cp FROM STDIN", *[data[i:i + 65536] for i in range(0, len(data), 65536)])
    took = time.time() - began
    got = [tags(msgs), rows(c.query("SELECT count(*), sum(a) FROM cp"))]
    check(f"COPY: {n} rows in {took:.1f} s", got == [[f"COPY {n}"], [[str(n), str(n * (n - 1) // 2)]]], got)
    msgs = copy_in(c, "COPY cp FROM STDIN", data, b"bad\n")
    check("COPY: all rows or none", error(msgs) == "22P04" and rows(c.query("SELECT count(*) FROM cp")) == [[str(n)]], msgs)
    c.close()


def limits(srv):
    c = srv.connect()
    c.sendall(make_parse("", "SELECT i, repeat('x', 1000) FROM range(200000) t(i)") + make_bind("", "") + make_execute("", 10) + make_sync())
    got = error(c.read_until_rfq())
    check("rows that wait to be fetched are bounded", got == "53200", got)
    check("the session goes on", rows(c.query("SELECT 1")) == [["1"]])
    c.query("SET statement_timeout = '300ms'")
    began = time.time()
    got = error(c.query("SELECT count(*) FROM range(3000000000) a(i) WHERE i % 7 = 3"))
    check("statement_timeout", got == "57014" and time.time() - began < 5, got)
    check("then the next statement runs", rows(c.query("SELECT 2")) == [["2"]])
    c.close()
    gone = [srv.connect() for _ in range(8)]
    for g in gone:
        g.sendall(make_query("SELECT count(*) FROM range(300000000000) a(i) WHERE i % 7 = 3"))
    time.sleep(1)
    for g in gone:
        g.close()
    c = srv.connect()
    began = time.time()
    got = rows(c.query("SELECT 3"))
    check("queries of clients that left stop", got == [["3"]] and time.time() - began < 8, (got, time.time() - began))
    c.close()
    slow = [srv.connect() for _ in range(6)]
    for g in slow:
        g.sendall(make_query("SELECT i, repeat('x', 100) FROM range(300000) t(i)"))
    time.sleep(1)
    c = srv.connect()
    began = time.time()
    got = rows(c.query("SELECT 4"))
    check("clients that don't read hold no engine", got == [["4"]] and time.time() - began < 8, (got, time.time() - began))
    c.close()
    for g in slow:
        g.close()
    k = PgConn("127.0.0.1", srv.pg_port)
    k.sendall(b"Q\x00\x00\x00")
    k.close()
    k = PgConn("127.0.0.1", srv.pg_port)
    k.sendall(make_startup(3, 0, [("user", "x")]) + b"p\x3f\xff\xff\xff")
    try:
        seen = b""
        while True:
            part = k.sock.recv(65536)
            if not part:
                break
            seen += part
        closed = True
    except Exception as e:
        closed = f"{type(e).__name__}"
    check("a long message before the password ends the connection", closed is True or srv.token is None, closed)
    k.close()


def crowds(srv):
    silent = [socket.create_connection(("127.0.0.1", srv.pg_port), timeout=10) for _ in range(600)]
    time.sleep(1.2)
    began = time.time()
    c = srv.connect()
    check("silent connections make room for a client", rows(c.query("SELECT 1")) == [["1"]] and time.time() - began < 5, time.time() - began)
    c.close()
    for k in silent:
        k.close()
    came = []

    def client():
        k = srv.connect()
        came.append(rows(k.query("SELECT 5")))
        k.close()

    crowd = [threading.Thread(target=client) for _ in range(300)]
    for t in crowd:
        t.start()
    for t in crowd:
        t.join()
    check("300 clients at once all sign in", came == [[["5"]]] * 300, len(came))


def lines(binary):
    """More clients wait for their turn than the server has threads."""
    with PgServer(binary, tls=False, queries=1) as srv:
        clients = [srv.connect() for _ in range(400)]
        first = srv.connect()
        first.settimeout(60)
        first.sendall(make_query("SELECT count(*) FROM generate_series(1, 100000000000) AS a(i) WHERE i % 7 = 3"))
        time.sleep(0.5)
        for i, c in enumerate(clients):
            c.settimeout(60)
            # Every third one sends its next statement ahead, and every fourth asks with the extended protocol.
            q = f"SELECT {i} + count(*) FROM generate_series(1, 1000)"
            c.sendall(make_parse("", q) + make_bind("", "", [], []) + make_describe(b"P", "") + make_execute("") + make_sync() if i % 4 == 1 else make_query(q))
            if i % 3 == 0:
                c.sendall(make_query(f"SELECT {i}"))
        time.sleep(0.5)
        began = time.time()
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.http_port}/v1/server", timeout=10) as r:
            r.read()
        c = srv.connect()
        c.query("SET application_name = 'x'")
        check("400 clients that wait hold up nobody else", time.time() - began < 1, time.time() - began)
        c.close()
        with socket.create_connection(("127.0.0.1", srv.pg_port), timeout=10) as k:
            k.sendall(make_cancel_request(clients[7].pid, clients[7].secret))
        began = time.time()
        got = error(clients[7].read_until_rfq())
        check("one that waits can be cancelled", got == "57014" and time.time() - began < 2, (got, time.time() - began))
        clients[8].close()
        with socket.create_connection(("127.0.0.1", srv.pg_port), timeout=10) as k:
            k.sendall(make_cancel_request(first.pid, first.secret))
        first.read_until_rfq()
        wrong = []
        for i, c in enumerate(clients):
            if i not in (7, 8):
                got = [rows(c.read_until_rfq())] + ([rows(c.read_until_rfq())] if i % 3 == 0 else [])
                if got != [[[str(i + 1000)]]] + ([[[str(i)]]] if i % 3 == 0 else []):
                    wrong.append((i, got))
                c.close()
        check("and all get their answers", not wrong, wrong[:3])
        c = srv.connect()
        check("no turn is lost", rows(c.query("SELECT 1")) == [["1"]])
        for q in ("SET x.y = 1", "BEGIN", "INSERT INTO nothing VALUES (1); SELECT 1", "ROLLBACK", "CREATE TABLE l (a INT); INSERT INTO l VALUES (1)", ""):
            c.query(q)
        check("nor by statements that need none, or several", rows(c.query("SELECT a FROM l")) == [["1"]])
        c.close()


def cancels(binary):
    """A cancel is meant for the statement under way, also between two of its messages, and for no later one."""
    with PgServer(binary, tls=False) as srv:
        c = srv.connect()
        c.settimeout(60)

        def cancel():
            with socket.create_connection(("127.0.0.1", srv.pg_port), timeout=10) as k:
                k.sendall(make_cancel_request(c.pid, c.secret))
                k.recv(1)  # The server closes once it is done.

        slow = "SELECT count(*) FROM generate_series(1, 20000000000) AS a(i) WHERE i % 7 = 3"
        c.sendall(make_parse("", slow) + make_bind("", "", [], []) + make_describe(b"P", "") + make_msg(b"H", b""))
        while c.read_msg()[0] != b"T":
            pass
        cancel()
        began = time.time()
        c.sendall(make_execute("") + make_sync())
        got = error(c.read_until_rfq())
        check("a cancel between Describe and Execute counts", got == "57014" and time.time() - began < 5, (got, time.time() - began))
        check("and only for that statement", rows(c.query("SELECT 1")) == [["1"]])
        cancel()
        check("one that comes when nothing is under way is ignored", rows(c.query("SELECT 2")) == [["2"]])
        c.sendall(make_parse("", "SELECT 3") + make_bind("", "", [], []) + make_execute("") + make_sync())
        check("with the extended protocol too", rows(c.read_until_rfq()) == [["3"]])
        c.query("CREATE TABLE cc (a INT)")
        # Enough to be inserted, or to fail, before CopyDone.
        for what, data in (("cancelled", b"1\n" * 2_000_000), ("malformed", b"x\n" * 2_000_000)):
            for ending in (b"", make_copy_done()):
                c.sendall(make_query("COPY cc FROM STDIN"))
                while c.read_msg()[0] != b"G":
                    pass
                if what == "cancelled":
                    cancel()
                c.sendall(make_copy_data(data))
                got = error(c.read_until_rfq())
                c.sendall(ending)
                time.sleep(0.1)
                cancel()
                then = rows(c.query("SELECT 4"))
                check(f"a cancel during or after a {what} COPY{' and its late CopyDone' * bool(ending)} leaves the next statement alone", got == {"cancelled": "57014", "malformed": "22P02"}[what] and then == [["4"]], (got, then))
        # As libpq sends it: a Sync before the rows, which the server ignores.
        c.sendall(make_parse("", "COPY cc FROM STDIN") + make_bind("", "") + make_execute("", 0) + make_sync())
        while c.read_msg()[0] != b"G":
            pass
        time.sleep(0.1)
        cancel()
        c.sendall(make_copy_data(b"1\n") + make_copy_done() + make_sync())
        got = error(c.read_until_rfq())
        check("a cancel during a COPY of the extended protocol counts after its first Sync too", got == "57014" and rows(c.query("SELECT 6")) == [["6"]], got)
        check("and nothing was copied", rows(c.query("SELECT count(*) FROM cc")) == [["0"]])
        c.close()
    with PgServer(binary, tls=False, queries=1) as srv:
        c = srv.connect()
        c.settimeout(60)
        others = [srv.connect() for _ in range(6)]
        for k in others:
            k.settimeout(60)
            k.sendall(make_query("SELECT sum(a.i * b.i) FROM range(0, 20000) a(i), range(0, 20000) b(i)"))
        time.sleep(0.3)
        began = time.time()
        c.query("SELECT pg_backend_pid()")
        waited = time.time() - began
        for k in others:
            k.read_until_rfq()
            k.close()
        cancel()
        then = rows(c.query("SELECT 5"))
        check("nor does one after a statement that waited and needed no engine", waited > 0.05 and then == [["5"]], (waited, then))
        c.close()


def hashed(binary, password):
    return json.loads(subprocess.run([binary, "auth", "hash-password"], input=password, capture_output=True, text=True, check=True).stdout)


def logins(binary):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "auth.json")
        users = {
            "reader": {**hashed(binary, "read it"), "scopes": ["query:execute"]},
            "writer": {**hashed(binary, "write it"), "scopes": ["query:execute", "query:mutate", "transaction:manage"]},
        }
        with open(path, "w") as f:
            json.dump({"users": users}, f)
        with PgServer(binary, token="the server's own", tls=False, extra_args=["--auth-config", path]) as srv:
            def sign_in(user, password):
                k = PgConn("127.0.0.1", srv.pg_port)
                msgs = k.startup_and_auth(user=user, password=password)
                return k, error(msgs)
            w, got = sign_in("writer", "write it")
            check("a user signs in", got is None, got)
            check("current_user", rows(w.query("SELECT current_user")) == [["writer"]], rows(w.query("SELECT current_user")))
            check("a writer writes", error(w.query("CREATE TABLE u (a INT)")) is None)
            w.query("BEGIN")
            w.query("INSERT INTO u VALUES (1)")
            check("in a transaction too", error(w.query("COMMIT")) is None and rows(w.query("SELECT a FROM u")) == [["1"]])
            r, got = sign_in("reader", "read it")
            check("a reader signs in", got is None, got)
            check("a reader reads", rows(r.query("SELECT a FROM u")) == [["1"]])
            got = [error(r.query(q)) for q in ["INSERT INTO u VALUES (2)", "DROP TABLE u", "BEGIN", "EXPLAIN ANALYZE DELETE FROM u", "COPY (DELETE FROM u RETURNING a) TO STDOUT"]]
            check("a reader changes nothing", got == ["42501"] * 5, got)
            got = [error(r.query(q)) for q in ["BEGIN READ ONLY", "SELECT a FROM u", "COMMIT", "BEGIN READ ONLY", "SET TRANSACTION READ WRITE", "ROLLBACK"]]
            check("a reader's block only reads", got == [None, None, None, None, "42501", None], got)
            got = error(copy_in(r, "COPY u FROM STDIN", b"3\n"))
            check("a reader's COPY neither", got == "42501", got)
            t, got = sign_in("anyone", "the server's own")
            check("the server's token is a password", got is None and error(t.query("SELECT 1")) is None, got)
            for k in (w, r, t):
                k.close()
            first = [sign_in("writer", "read it")[1], sign_in("nobody", "read it")[1], sign_in("reader", "")[1]]
            check("wrong passwords", first == ["28P01"] * 3, first)
            for _ in range(20):
                k, got = sign_in("reader", "guess")
                k.close()
            check("guessing is slowed down", got == "53300", got)
        with PgServer(binary, token=None, tls=False, extra_args=["--auth-config", path]) as srv:
            k = PgConn("127.0.0.1", srv.pg_port)
            got = error(k.startup_and_auth(user="nobody", password="x"))
            check("without a token nobody else comes in", got == "28P01", got)
            k.close()


def main():
    binary = os.path.abspath(sys.argv[1])
    with PgServer(binary, token="session-token", tls=False, queries=4) as srv:
        for part in (settings, transactions, read_only_blocks, read_only_sequences, copies, limits, crowds):
            part(srv)
    lines(binary)
    cancels(binary)
    logins(binary)
    read_only_server(binary)
    with PgServer(binary, token=None, tls=False, allow_writes=False) as srv:
        c = srv.connect()
        c.query("BEGIN")
        got = [error(c.query("CREATE TABLE no (a INT)")), error(c.query("ROLLBACK")), error(c.query("CREATE TABLE no (a INT)")), error(c.query("BEGIN READ WRITE"))]
        check("a server that only reads", got == ["25006", None, "25006", "25006"], got)
        c.close()
    print("sessions.py: " + ("ALL PASSED" if failed == 0 else f"{failed} WRONG"))
    sys.exit(failed != 0)


if __name__ == "__main__":
    main()
