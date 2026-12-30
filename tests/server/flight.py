"""Arrow Flight and Flight SQL at `iceblood serve --flight-listen`, with pyarrow, the ADBC driver and a client that speaks HTTP/2 badly.

Usage: python3 tests/server/flight.py /path/to/iceblood
Needs openssl, pyarrow and adbc-driver-flightsql.
"""
import base64, json, os, socket, ssl, struct, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
import pyarrow as pa
import pyarrow.flight as fl
import adbc_driver_flightsql.dbapi as flightsql

BIN = os.path.abspath(sys.argv[1])
SVC = "/arrow.flight.protocol.FlightService/"
failed = 0


def check(what, ok, got=""):
    global failed
    if not ok:
        failed += 1
    print(("ok    " if ok else "WRONG ") + what + ("" if ok else f": {str(got)[:600]}"), flush=True)


def outcome(f):
    """The class of the error that `f` ends with, or what it returns."""
    try:
        return f()
    # pyarrow takes a query that was cancelled for Ctrl-C.
    except (Exception, KeyboardInterrupt) as e:
        return type(e).__name__


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, folder, *more, token=None, writes=True, cert=None):
        self.port, self.http = free_port(), free_port()
        env = {k: v for k, v in os.environ.items() if k != "ICEBLOOD_TOKEN"}
        if token:
            env["ICEBLOOD_TOKEN"] = token
        args = [BIN, "serve", "--no-init", "--folder", folder, "--listen", f"127.0.0.1:{self.http}", "--flight-listen", f"127.0.0.1:{self.port}", *more]
        self.log = tempfile.TemporaryFile()
        self.p = subprocess.Popen(args + (["--allow-writes"] if writes else []), env=env, stdout=self.log, stderr=self.log)
        end = time.monotonic() + 20
        while time.monotonic() < end:
            try:
                socket.create_connection(("127.0.0.1", self.port), 1).close()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("the server didn't start: " + self.said())

    def said(self):
        self.log.seek(0)
        return self.log.read().decode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.p.terminate()
        self.p.wait()

    def client(self):
        # Clients of one process share a connection otherwise.
        return fl.FlightClient(f"grpc://127.0.0.1:{self.port}", generic_options=[("grpc.use_local_subchannel_pool", 1)])

    def memory(self):
        with open(f"/proc/{self.p.pid}/status") as f:
            return next(int(x.split()[1]) // 1024 for x in f if x.startswith("VmRSS"))


def command(sql):
    return fl.FlightDescriptor.for_command(sql.encode())


def read(client, sql, options=None):
    info = client.get_flight_info(command(sql), options)
    return client.do_get(info.endpoints[0].ticket, options).read_all()


# ---- pyarrow and ADBC ----

def with_pyarrow(srv):
    c = srv.client()
    info = c.get_flight_info(command("SELECT 40 + 2 AS answer, 'hello' AS greeting, CAST(12.34 AS DECIMAL(10, 2)) AS price"))
    check("the columns of a flight", info.schema.names == ["answer", "greeting", "price"], info.schema)
    t = c.do_get(info.endpoints[0].ticket).read_all()
    check("its row", [str(x[0].as_py()) for x in t.columns] == ["42", "hello", "12.34"], t)
    check("a ticket serves twice", c.do_get(info.endpoints[0].ticket).read_all() == t)
    check("GetSchema", c.get_schema(command("SELECT 1 AS a")).schema.names == ["a"])
    check("SQL as a ticket", c.do_get(fl.Ticket(b"SELECT 1 AS a")).read_all().to_pydict() == {"a": [1]})
    big = read(c, "SELECT i, 'payload-value-' || CAST(i AS VARCHAR) AS txt FROM generate_series(1, 1500000) AS g(i)")
    check("1.5 million rows", big.num_rows == 1500000 and big["i"].to_numpy().sum() == 1500000 * 1500001 // 2 and big["txt"][-1].as_py() == "payload-value-1500000", big.num_rows)
    wide = read(c, "SELECT repeat('x', 3000000) AS a FROM generate_series(1, 5)")
    check("rows of 3 MB", [len(x) for x in wide["a"].to_pylist()] == [3000000] * 5)
    check("no rows", read(c, "SELECT 1 AS a WHERE false").to_pydict() == {"a": []})
    check("a table that isn't there", outcome(lambda: read(c, "SELECT * FROM missing")) == "FlightServerError" or outcome(lambda: read(c, "SELECT * FROM missing")) == "ArrowKeyError", outcome(lambda: read(c, "SELECT * FROM missing")))
    got = outcome(lambda: read(c, "SELECT CAST('x' || CAST(i AS VARCHAR) AS INT) FROM generate_series(1, 10) AS g(i)"))
    check("a query that fails while it runs", isinstance(got, str), got)
    check("the connection still serves", read(c, "SELECT 99 AS a").to_pydict() == {"a": [99]})
    check("actions", {a.type for a in c.list_actions()} == {"CreatePreparedStatement", "ClosePreparedStatement", "BeginTransaction", "EndTransaction", "CancelFlightInfo", "CancelQuery"})
    check("an unknown action", isinstance(outcome(lambda: list(c.do_action(fl.Action("Shutdown", b"")))), str))
    check("DoExchange", outcome(lambda: c.do_exchange(command("x"))[1].read_all()) == "ArrowNotImplementedError", outcome(lambda: c.do_exchange(command("x"))[1].read_all()))

    # A reader that takes a while beside others on the same connection.
    slow = c.do_get(fl.Ticket(b"SELECT i, repeat('y', 100) AS t FROM generate_series(1, 2000000) AS g(i)"))
    n = slow.read_chunk().data.num_rows
    beside = [read(c, f"SELECT {i} AS a")["a"][0].as_py() for i in range(20)]
    check("others are answered beside a reader that rests", beside == list(range(20)), beside)
    n += slow.read_all().num_rows
    check("and that gets all its rows", n == 2000000, n)

    # One that leaves.
    began = time.monotonic()
    got = outcome(lambda: c.do_get(fl.Ticket(b"SELECT count(*) AS n FROM generate_series(1, 100000000000) AS g(i)"), fl.FlightCallOptions(timeout=0.5)).read_all())
    check("a query can be left", got == "FlightTimedOutError" and time.monotonic() - began < 5, got)
    began = time.monotonic()
    check("and the next one runs", read(c, "SELECT 5 AS a")["a"][0].as_py() == 5 and time.monotonic() - began < 5)

    # One that is cancelled by its ticket.
    info = c.get_flight_info(command("SELECT i, repeat('z', 200) AS t FROM generate_series(1, 200000000) AS g(i)"))
    rows = c.do_get(info.endpoints[0].ticket)
    rows.read_chunk()
    raw = info.serialize()
    said = list(c.do_action(fl.Action("CancelFlightInfo", b"\x0a" + varint(len(raw)) + raw)))[0].body.to_pybytes()
    check("CancelFlightInfo", said == b"\x08\x01", said)
    check("ends the query", isinstance(outcome(rows.read_all), str))
    said = list(c.do_action(fl.Action("CancelFlightInfo", b"\x0a" + varint(len(raw)) + raw)))[0].body.to_pybytes()
    check("and says so again", said == b"\x08\x01", said)

    # Another answer may have taken all the room that the client gives. Then the word comes later.
    act = b"\x0a" + varint(len(raw)) + raw
    act = b"\x0a\x10CancelFlightInfo\x12" + varint(len(act)) + act
    r = Raw(srv.port)
    r.send(frame(SETTINGS, 0, 0, struct.pack(">HI", 4, 0)) + frame(HEADERS, 4, 1, block("DoAction")) + frame(DATA, 1, 1, grpc(act)))
    f = r.until(HEADERS)
    check("a cancelled query for a client without room", isinstance(f, tuple) and not f[1] & 1 and r.until(HEADERS, DATA, timeout=0.5) == "silence", f)
    r.send(frame(WINDOW, 0, 1, struct.pack(">I", 4)))
    r.send(frame(WINDOW, 0, 1, struct.pack(">I", 1000)))
    part, rest, end = r.until(HEADERS, DATA), r.until(HEADERS, DATA), r.until(HEADERS, DATA)
    check("is answered once it has some", part[3] + rest[3] == grpc(b"\x0a\x02\x08\x01") and end[0] == HEADERS and end[1] & 1, (part, rest, end))
    r.close()

    def many(k, out):
        me = srv.client()
        out[k] = all(read(me, f"SELECT {k} * 1000 + {i} AS a")["a"][0].as_py() == k * 1000 + i for i in range(20))
    out = [False] * 32
    ts = [threading.Thread(target=many, args=(k, out)) for k in range(32)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    check("32 clients side by side", all(out), out)


def varint(n):
    out = bytearray()
    while n >= 0x80:
        out.append(n & 0x7F | 0x80)
        n >>= 7
    return bytes(out + bytes([n]))


def with_adbc(srv):
    uri = f"grpc://127.0.0.1:{srv.port}"
    with flightsql.connect(uri, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SELECT 10 AS a, 'ice' AS b, true AS c")
        check("ADBC: a query", cur.fetch_arrow_table().to_pydict() == {"a": [10], "b": ["ice"], "c": [True]})
        cur.execute("CREATE TABLE items (id BIGINT, name VARCHAR)")
        cur.execute("INSERT INTO items VALUES (1, 'alpha'), (2, 'beta'), (3, 'gamma')")
        cur.execute("SELECT id, name FROM items ORDER BY id")
        check("ADBC: a change is made once", cur.fetch_arrow_table().to_pydict() == {"id": [1, 2, 3], "name": ["alpha", "beta", "gamma"]})
        n = cur.adbc_statement.set_sql_query("UPDATE items SET name = 'delta' WHERE id > 1") or cur.adbc_statement.execute_update()
        check("ADBC: how many rows it changed", n == 2, n)
        cur.execute("SELECT id FROM items WHERE id >= ? AND name <> ? ORDER BY id", (1, "delta"))
        check("ADBC: parameters", cur.fetch_arrow_table().to_pydict() == {"id": [1]})
        cur.execute("INSERT INTO items VALUES (?, ?)", (4, "x'y"))
        cur.execute("SELECT name FROM items WHERE id = 4")
        check("ADBC: parameters of a change", cur.fetchall() == [("x'y",)])
        cur.execute("DELETE FROM items WHERE id = 4")
        info = conn.adbc_get_info()
        check("ADBC: who the server is", info["vendor_name"] == "iceblood", info)
        objs = conn.adbc_get_objects(depth="tables").read_all().to_pylist()
        names = [t["table_name"] for o in objs for s in o["catalog_db_schemas"] or [] for t in s["db_schema_tables"] or []]
        check("ADBC: tables", names == ["items"], objs)
        cur.execute("CREATE TABLE going AS SELECT 1 AS a")
        cur.execute("CREATE VIEW broken AS SELECT a FROM going")
        cur.execute("DROP TABLE going")
        objs = conn.adbc_get_objects(depth="columns").read_all().to_pylist()
        names = {t["table_name"]: [c["column_name"] for c in t["table_columns"]] for o in objs for s in o["catalog_db_schemas"] or [] for t in s["db_schema_tables"] or []}
        check("ADBC: columns, beside a view that can't be read", names.get("items") == ["id", "name"], objs)
        cur.execute("DROP VIEW broken")
        check("ADBC: a table's columns", conn.adbc_get_table_schema("items").names == ["id", "name"])
        check("ADBC: table types", conn.adbc_get_table_types() == ["TABLE"], conn.adbc_get_table_types())

    # The driver ties a cursor to the transaction in which it was opened.
    with flightsql.connect(uri) as conn:
        def run(q):
            with conn.cursor() as cur:
                cur.execute(q)
                return cur.fetchall() if q.startswith("SELECT") else None
        count = lambda: run("SELECT count(*) FROM items")[0][0]
        run("INSERT INTO items VALUES (4, 'gone')")
        check("ADBC: a transaction sees its rows", count() == 4)
        conn.rollback()
        check("ADBC: rollback", count() == 3)
        run("INSERT INTO items VALUES (5, 'kept')")
        conn.commit()
        check("ADBC: commit", count() == 4)

    c = srv.client()
    check("ListFlights", [f.descriptor.path for f in c.list_flights()] == [[b"items"]])
    check("a filter for it", list(c.list_flights(b"nothing")) == [])
    info = c.get_flight_info(fl.FlightDescriptor.for_path("items"))
    check("a table by its path", c.do_get(info.endpoints[0].ticket).read_all().num_rows == 4)
    check("no path escapes its quotes", isinstance(outcome(lambda: c.get_flight_info(fl.FlightDescriptor.for_path('items" WHERE false --'))), str))
    try:
        w, _ = c.do_put(fl.FlightDescriptor.for_path("items"), pa.schema([("id", pa.int64())]))
        w.write_table(pa.table({"id": [1]}))
        w.close()
        got = "loaded"
    except Exception as e:
        got = type(e).__name__
    check("DoPut of rows is refused", got == "ArrowNotImplementedError", got)


def lines(folder):
    """More clients wait for their turn than the server has threads."""
    with Server(folder, "--queries", "1") as srv:
        def get(r, id, method, body):
            r.send(frame(HEADERS, 4, id, block(method)) + frame(DATA, 1, id, body))
        def ticket(sql):
            return grpc(b"\x0a" + varint(len(sql)) + sql.encode())
        c = srv.client()
        long = "SELECT count(*) FROM generate_series(1, 100000000000) AS a(i) WHERE i % 7 = 3"
        waits = c.get_flight_info(command("SELECT 7 AS a"))
        first = Raw(srv.port)
        get(first, 1, "DoGet", ticket(long))
        time.sleep(0.5)
        clients = [Raw(srv.port) for _ in range(400)]
        for i, r in enumerate(clients):
            get(r, 1, "DoGet", ticket(f"SELECT {i} AS a"))
            if i % 3 == 0:
                get(r, 3, "GetFlightInfo", ask(f"SELECT {i} AS a"))
        time.sleep(0.5)
        began = time.monotonic()
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.http}/v1/server", timeout=10) as r:
            r.read()
        list(c.list_actions())
        check("400 clients that wait hold up nobody else", time.monotonic() - began < 1, time.monotonic() - began)

        # One is cancelled by its ticket and one by its client, and one leaves.
        out = []
        t = threading.Thread(target=lambda: out.append(outcome(lambda: srv.client().do_get(waits.endpoints[0].ticket).read_all())))
        t.start()
        time.sleep(0.5)
        raw = waits.serialize()
        said = list(c.do_action(fl.Action("CancelFlightInfo", b"\x0a" + varint(len(raw)) + raw)))[0].body.to_pybytes()
        t.join(3)
        check("one that waits can be cancelled", said == b"\x08\x01" and not t.is_alive() and isinstance(out[0], str), (said, out))
        clients[7].send(frame(RST, 0, 1, b"\0\0\0\x08"))
        get(clients[7], 3, "ListActions", grpc(b""))
        f = clients[7].until(HEADERS, timeout=3)
        check("a call that was given up doesn't hold up the next", isinstance(f, tuple) and f[2] == 3, f)
        clients[8].close()
        first.close()

        def answers(r, want):
            """The streams on which data came and then the end."""
            data, done = set(), set()
            while len(done) < want:
                f = r.until(DATA, HEADERS, timeout=30)
                if not isinstance(f, tuple):
                    break
                (data if f[0] == DATA else done if f[1] & 1 else set()).add(f[2])
            return data & done
        wrong = [i for i, r in enumerate(clients) if i not in (7, 8) and answers(r, 2 if i % 3 == 0 else 1) != ({1, 3} if i % 3 == 0 else {1})]
        check("and all get their answers", not wrong, wrong[:5])
        for r in clients:
            r.close()
        check("no turn is lost", read(c, "SELECT 1 AS a").to_pydict() == {"a": [1]})
        with ThreadPoolExecutor(64) as pool:
            got = list(pool.map(lambda i: outcome(lambda: read(srv.client(), f"SELECT {i} AS a")["a"][0].as_py()), range(300)))
        check("300 queries of 64 clients in one line", got == list(range(300)), [x for i, x in enumerate(got) if x != i][:5])


# ---- Who may call ----

def basic(user, password):
    return b"Basic " + base64.b64encode(f"{user}:{password}".encode())


def signed(value):
    return fl.FlightCallOptions(headers=[(b"authorization", value)])


def hashed(password):
    return json.loads(subprocess.run([BIN, "auth", "hash-password"], input=password, capture_output=True, text=True, check=True).stdout)


def logins(folder):
    path = os.path.join(folder, "auth.json")
    all_scopes = ["query:execute", "query:mutate", "transaction:manage"]
    with open(path, "w") as f:
        json.dump({
            "users": {"reader": {**hashed("read it"), "scopes": ["query:execute"]}, "writer": {**hashed("write it"), "scopes": all_scopes}},
            "api_keys": {"a key of the loader": {"subject": "loader", "scopes": all_scopes}},
        }, f)
    tables = os.path.join(folder, "own")
    os.mkdir(tables)
    with Server(tables, "--auth-config", path, token="the server's own") as srv:
        c = srv.client()
        no = "FlightUnauthenticatedError"
        check("nobody", outcome(lambda: read(c, "SELECT 1")) == no, outcome(lambda: read(c, "SELECT 1")))
        for what, value in [("a wrong token", b"Bearer wrong"), ("a wrong password", basic("reader", "x")), ("an empty token", b"Bearer "), ("no kind", b"the server's own"),
                            ("a token that isn't Base64", b"Bearer basic.%%%"), ("an unknown user", basic("nobody", "read it"))]:
            check(what, outcome(lambda: read(c, "SELECT 1", signed(value))) == no, outcome(lambda: read(c, "SELECT 1", signed(value))))
        check("an unsigned list of actions", outcome(lambda: list(c.list_actions())) == no)
        check("a handshake with a wrong password", outcome(lambda: c.authenticate_basic_token("reader", "x")) == no)
        reader = fl.FlightCallOptions(headers=[c.authenticate_basic_token("reader", "read it")])
        writer = signed(basic("writer", "write it"))
        loader = signed(b"Bearer a key of the loader")
        for who, o in [("reader", reader), ("writer", writer), ("loader", loader)]:
            got = read(c, "SELECT current_user AS a", o)["a"][0].as_py()
            check(f"{who} signs in", got == who, got)
        check("the server's token", read(c, "SELECT 1 AS a", signed(b"Bearer the server's own")).num_rows == 1)
        check("as a password", read(c, "SELECT 1 AS a", signed(basic("anyone", "the server's own"))).num_rows == 1)
        for user, password in [("writer", "write it"), ("anyone", "the server's own")]:
            with flightsql.connect(f"grpc://127.0.0.1:{srv.port}", db_kwargs={"username": user, "password": password}, autocommit=True) as conn, conn.cursor() as cur:
                cur.execute("SELECT 5")
                check(f"ADBC: {user} signs in", cur.fetchone() == (5,))
        read(c, "CREATE TABLE t (a BIGINT)", writer)
        read(c, "INSERT INTO t VALUES (1)", writer)
        check("a reader reads", read(c, "SELECT a FROM t", reader).to_pydict() == {"a": [1]})
        denied = "FlightUnauthorizedError"
        for q in ["INSERT INTO t VALUES (2)", "DROP TABLE t", "EXPLAIN ANALYZE DELETE FROM t", "DELETE FROM t RETURNING a"]:
            got = outcome(lambda: read(c, q, reader))
            check(f"a reader can't {q}", got == denied, got)
            got = outcome(lambda: c.do_get(fl.Ticket(q.encode()), reader).read_all())
            check("nor with it as a ticket", got == denied, got)
        got = outcome(lambda: list(c.do_action(fl.Action("BeginTransaction", b""), reader)))
        check("nor begin a transaction", got == denied, got)
        check("nothing changed", read(c, "SELECT a FROM t", writer).to_pydict() == {"a": [1]})

        # What belongs to one is nothing to the others.
        anys = b"type.googleapis.com/arrow.flight.protocol.sql."
        def packed(kind, body):
            return b"\x0a" + varint(len(anys + kind)) + anys + kind + b"\x12" + varint(len(body)) + body
        def field(n, x):
            return bytes([n << 3 | 2]) + varint(len(x)) + x
        made = list(c.do_action(fl.Action("CreatePreparedStatement", packed(b"ActionCreatePreparedStatementRequest", field(1, b"SELECT a FROM t"))), writer))[0].body.to_pybytes()
        at = made.index(b"\x12") + 1
        while made[at] & 0x80:
            at += 1
        body = made[at + 1:]
        handle = body[2:2 + body[1]]
        use = fl.FlightDescriptor.for_command(packed(b"CommandPreparedStatementQuery", field(1, handle)))
        check("a prepared statement", c.get_flight_info(use, writer).schema.names == ["a"])
        check("isn't there for others", isinstance(outcome(lambda: c.get_flight_info(use, loader)), str))
        list(c.do_action(fl.Action("ClosePreparedStatement", packed(b"ActionClosePreparedStatementRequest", field(1, handle))), loader))
        check("who can't close it", c.get_flight_info(use, writer).schema.names == ["a"])
        begun = list(c.do_action(fl.Action("BeginTransaction", packed(b"ActionBeginTransactionRequest", b"")), writer))[0].body.to_pybytes()
        tx = begun[-(len(begun) - begun.rindex(b"\x0a") - 2):]
        inside = fl.FlightDescriptor.for_command(packed(b"CommandStatementQuery", field(1, b"SELECT a FROM t") + field(2, tx)))
        check("a transaction", c.get_flight_info(inside, writer).schema.names == ["a"])
        check("isn't there for others either", isinstance(outcome(lambda: c.get_flight_info(inside, loader)), str))
        end = fl.Action("EndTransaction", packed(b"ActionEndTransactionRequest", field(1, tx) + b"\x10\x01"))
        check("who can't end it", isinstance(outcome(lambda: list(c.do_action(end, loader))), str))
        check("but its owner can", outcome(lambda: list(c.do_action(end, writer))) == [], outcome(lambda: list(c.do_action(end, writer))))
        info = c.get_flight_info(command("SELECT i, repeat('z', 200) AS t FROM generate_series(1, 200000000) AS g(i)"), writer)
        rows = c.do_get(info.endpoints[0].ticket, writer)
        rows.read_chunk()
        raw = info.serialize()
        said = list(c.do_action(fl.Action("CancelFlightInfo", b"\x0a" + varint(len(raw)) + raw), loader))[0].body.to_pybytes()
        check("others can't cancel a query", said == b"\x08\x03" and rows.read_chunk().data.num_rows > 0, said)
        rows.cancel()

        got = [outcome(lambda: read(srv.client(), "SELECT 1", signed(basic("reader", f"guess {i}")))) for i in range(25)]
        check("guessing is slowed down", got[-1] != no, got)

    with Server(tables, "--auth-config", path) as srv:
        check("without a token nobody else comes in", outcome(lambda: read(srv.client(), "SELECT 1", signed(b"Bearer "))) == no)
    with Server(tables, writes=False) as srv:
        c = srv.client()
        check("a server that only reads", isinstance(outcome(lambda: read(c, "INSERT INTO t VALUES (2)")), str) and read(c, "SELECT a FROM t").num_rows == 1)
        check("has no transactions", isinstance(outcome(lambda: list(c.do_action(fl.Action("BeginTransaction", b"")))), str))


def over_tls(folder):
    cert, key = f"{folder}/cert.pem", f"{folder}/key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1", "-keyout", key, "-out", cert, "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1", "-addext", "basicConstraints=critical,CA:FALSE"], check=True, capture_output=True)
    with Server(folder, "--cert", cert, "--key", key, token="secret") as srv:
        with open(cert, "rb") as f:
            c = fl.FlightClient(f"grpc+tls://localhost:{srv.port}", tls_root_certs=f.read())
        o = fl.FlightCallOptions(headers=[c.authenticate_basic_token("anyone", "secret")])
        check("TLS", read(c, "SELECT 7 * 6 AS a", o).to_pydict() == {"a": [42]})
        check("many bytes over TLS", read(c, "SELECT i FROM generate_series(1, 1000000) AS g(i)", o).num_rows == 1000000)
        check("without a token", outcome(lambda: read(c, "SELECT 1")) == "FlightUnauthenticatedError")
        got = outcome(lambda: read(srv.client(), "SELECT 1"))
        check("not without TLS", got == "FlightUnavailableError", got)
        ctx = ssl.create_default_context(cafile=cert)
        ctx.set_alpn_protocols(["http/1.1"])
        got = outcome(lambda: ctx.wrap_socket(socket.create_connection(("127.0.0.1", srv.port), 5), server_hostname="localhost").selected_alpn_protocol())
        check("only h2 is spoken", got != "http/1.1", got)


def settings(folder):
    def run(*args, env=None):
        p = subprocess.run([BIN, *args], capture_output=True, text=True, timeout=20, env={**{k: v for k, v in os.environ.items() if k != "ICEBLOOD_TOKEN"}, **(env or {})})
        return p.returncode, p.stderr
    base = ["serve", "--no-init", "--folder", folder, "--listen", f"127.0.0.1:{free_port()}", "--flight-listen"]
    code, said = run(*base, f"0.0.0.0:{free_port()}")
    check("an open address needs a token", code != 0 and "ICEBLOOD_TOKEN" in said, said)
    code, said = run(*base, "nonsense")
    check("an address that isn't one", code != 0 and "--flight-listen" in said, said)
    with Server(folder) as srv:
        with socket.create_connection(("127.0.0.1", srv.http), 5) as s:
            s.sendall(PREFACE)
            check("the other address speaks no HTTP/2", not s.recv(100).startswith(b"\0\0"))


# ---- Clients that mean no good ----

PREFACE = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
DATA, HEADERS, RST, SETTINGS, PING, GOAWAY, WINDOW, CONTINUATION = 0, 1, 3, 4, 6, 7, 8, 9


def frame(kind, flags, stream, body=b""):
    return struct.pack(">I", len(body))[1:] + bytes([kind, flags]) + struct.pack(">I", stream) + body


def text(s):
    s = s.encode()
    assert len(s) < 127
    return bytes([len(s)]) + s


def block(method="GetFlightInfo", more=()):
    head = [(":method", "POST"), (":scheme", "http"), (":path", SVC + method), (":authority", "127.0.0.1"), ("content-type", "application/grpc"), ("te", "trailers"), *more]
    return b"".join(b"\0" + text(k) + text(v) for k, v in head)


def grpc(message):
    return b"\0" + struct.pack(">I", len(message)) + message


def ask(sql):
    sql = sql.encode()
    return grpc(b"\x08\x02\x12" + varint(len(sql)) + sql)


class Raw:
    def __init__(self, port, hello=True):
        self.s = socket.create_connection(("127.0.0.1", port), 10)
        self.rx = b""
        if hello:
            self.send(PREFACE + frame(SETTINGS, 0, 0))

    def send(self, b):
        """Whether the server still took it."""
        try:
            self.s.sendall(b)
            return True
        except OSError:
            return False

    def next(self, timeout=10):
        """The next frame, or None once the server has closed the connection."""
        self.s.settimeout(timeout)
        try:
            while len(self.rx) < 9 or len(self.rx) < 9 + int.from_bytes(self.rx[:3], "big"):
                b = self.s.recv(65536)
                if not b:
                    return None
                self.rx += b
        except TimeoutError:
            return "silence"
        except OSError:
            return None
        n = int.from_bytes(self.rx[:3], "big")
        f = (self.rx[3], self.rx[4], int.from_bytes(self.rx[5:9], "big"), self.rx[9:9 + n])
        self.rx = self.rx[9 + n:]
        return f

    def until(self, *kinds, timeout=10):
        while True:
            f = self.next(timeout)
            if f is None or f == "silence" or f[0] in kinds:
                return f

    def goodbye(self):
        """The error code with which the server ends the connection, or None if it says nothing."""
        f = self.until(GOAWAY)
        return int.from_bytes(f[3][4:8], "big") if isinstance(f, tuple) else f

    def close(self):
        self.s.close()


def hostile(folder):
    with Server(folder, token="secret") as srv:
        def alive(what, within=10):
            began = time.monotonic()
            got = outcome(lambda: read(srv.client(), "SELECT 1 AS a", signed(b"Bearer secret")).num_rows)
            check(f"{what}: others are served", got == 1 and time.monotonic() - began < within, (got, time.monotonic() - began))
        me = [("authorization", "Bearer secret")]
        ends = lambda what, r, codes: check(what, (got := r.goodbye()) in codes, got)
        before = srv.memory()

        r = Raw(srv.port, hello=False)
        r.send(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        ends("HTTP/1.1", r, (1, None))
        r = Raw(srv.port)
        r.send(frame(SETTINGS, 0, 0, b"\0\0\0\0\0"))
        ends("settings of a wrong length", r, (6,))
        r = Raw(srv.port)
        r.send(b"\xff\xff\xff\0\0\0\0\0\1" + b"x" * 1000)
        ends("a frame of 16 MB", r, (6,))
        r = Raw(srv.port)
        r.send(frame(DATA, 0, 1, b"x"))
        ends("data of no call", r, (1, 5))
        r = Raw(srv.port)
        r.send(frame(HEADERS, 4, 2, block()))
        ends("an even stream", r, (1,))
        r = Raw(srv.port)
        r.send(frame(HEADERS, 4, 1, b"\xff" * 40))
        ends("broken headers", r, (9,))
        r = Raw(srv.port)
        r.send(frame(HEADERS, 0, 1, block()) + frame(PING, 0, 0, b"12345678"))
        ends("a ping between headers", r, (1,))
        r = Raw(srv.port)
        r.send(frame(WINDOW, 0, 0, b"\x7f\xff\xff\xff"))
        ends("a window past its end", r, (3,))
        r = Raw(srv.port)
        r.send(frame(HEADERS, 0, 1, block()))
        r.send(frame(CONTINUATION, 0, 1) * 5000)
        ends("headers without an end", r, (11, None))
        r = Raw(srv.port)
        r.send(frame(HEADERS, 0, 1, block()))
        n = 0
        while n < 1000 and r.send(frame(CONTINUATION, 0, 1, b"\0" + text("a") + text("b" * 100) * 1 + (b"\0" + text("a") + text("b" * 100)) * 150)):
            n += 1
        check("megabytes of headers", n < 1000 and r.goodbye() in (11, None), n)
        r = Raw(srv.port)
        # One header of 4 KB in the table, and then a byte for each use of it.
        r.send(frame(HEADERS, 4, 1, block() + b"\x40" + text("a") + b"\x7f\xa1\x1e" + b"b" * 4000 + b"\xbe" * 12000))
        ends("a small header block that grows large", r, (11, None))
        for r in [Raw(srv.port) for _ in range(20)]:
            r.send(frame(HEADERS, 4, 1, block()) + frame(DATA, 0, 1, b"x" * 16384) * 4)
            f = r.until(HEADERS)
            check("a call without a token", isinstance(f, tuple), f) if not isinstance(f, tuple) else None
            r.send(frame(DATA, 0, 1, b"x" * 16384) * 64)
            r.close()
        alive("garbage")

        r = Raw(srv.port)
        for i in range(20000):
            if not r.send((frame(HEADERS, 4, 2 * i + 1, block(more=me)) + frame(RST, 0, 2 * i + 1, b"\0\0\0\x08"))):
                break
        check("calls that are reset at once", i < 19999 and r.goodbye() in (11, None), i)
        r = Raw(srv.port)
        for i in range(20000):
            if not r.send(frame(PING, 0, 0, b"12345678") * 10):
                break
        check("a flood of pings", i < 19999, i)
        r = Raw(srv.port)
        r.send(frame(SETTINGS, 0, 0) * 5000)
        ends("a flood of settings", r, (11, None))
        r = Raw(srv.port)
        r.send(frame(HEADERS, 4, 1, block(more=me)) + frame(DATA, 0, 1) * 5000)
        ends("a flood of empty data", r, (11, None))
        r = Raw(srv.port)
        r.send(b"".join(frame(HEADERS, 4, 2 * i + 1, block(more=me)) for i in range(150)))
        f = r.until(RST, GOAWAY)
        check("more than 100 calls at once", isinstance(f, tuple), f)
        r.close()
        alive("floods")

        # Bodies that never end, and answers that nobody takes.
        held = []
        for _ in range(40):
            r = Raw(srv.port)
            r.send(b"".join(frame(HEADERS, 4, 2 * i + 1, block("DoPut", me)) for i in range(50)))
            sent = 0
            r.s.settimeout(0.5)
            try:
                for i in range(50):
                    for _ in range(60):
                        r.s.sendall(frame(DATA, 0, 2 * i + 1, b"x" * 16384))
                        sent += 16384
            except OSError:
                pass
            held.append(r)
        check("bodies that never end take no more than their room", srv.memory() - before < 1300, srv.memory() - before)
        alive("bodies")
        for r in held:
            r.close()
        held = []
        for _ in range(40):
            r = Raw(srv.port)
            sql = "SELECT i, repeat('z', 200) AS t FROM generate_series(1, 5000000) AS g(i)".encode()
            r.send(frame(SETTINGS, 0, 0, struct.pack(">HI", 4, 0)) + frame(HEADERS, 4, 1, block("DoGet", me)) + frame(DATA, 1, 1, grpc(b"\x0a" + varint(len(sql)) + sql)))
            held.append(r)
        time.sleep(2)
        alive("answers that nobody takes")
        check("they take no memory to speak of", srv.memory() - before < 1500, srv.memory() - before)
        for r in held:
            r.close()

        r = Raw(srv.port)
        r.send(frame(HEADERS, 4, 1, block(more=me)) + frame(DATA, 1, 1, b"\1" + ask("SELECT 1")[1:]))
        f = r.until(HEADERS)
        check("a compressed message is refused", isinstance(f, tuple) and f[1] & 1, f)
        r.send(frame(HEADERS, 4, 3, block(more=me)) + frame(DATA, 1, 3, b"\0\xff\xff\xff\xff" + b"x"))
        f = r.until(HEADERS)
        check("so is one that is cut off", isinstance(f, tuple) and f[1] & 1, f)
        r.send(frame(HEADERS, 4, 5, block(more=me + [("origin", "http://evil.example")])) + frame(DATA, 1, 5, ask("SELECT 1")))
        f = r.until(HEADERS)
        check("and a web page", isinstance(f, tuple) and f[1] & 1, f)
        r.send(frame(HEADERS, 4, 7, block(more=me)) + frame(DATA, 1, 7, ask("SELECT 1 AS a")))
        f = r.until(DATA)
        check("the connection still serves", isinstance(f, tuple) and f[2] == 7, f)
        r.close()

        # Connections that never sign in: 128 are let in, and give way to the next after a second.
        idle = [Raw(srv.port, hello=i % 2 == 0) for i in range(600)]
        alive("600 clients that never sign in", 10)
        for r in idle:
            r.close()
        # Only sockets count, since the threads have files of their own, more of them on larger machines.
        def sockets():
            n = 0
            for x in os.listdir(f"/proc/{srv.p.pid}/fd"):
                try:
                    n += os.readlink(f"/proc/{srv.p.pid}/fd/{x}").startswith("socket:")
                except FileNotFoundError:
                    pass
            return n
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and sockets() > 50:
            time.sleep(0.1)
        left = sockets()
        check("nothing stays behind", left <= 50, left)
        check("the server is still the same", srv.p.poll() is None and "panic" not in srv.said(), srv.said()[-600:])

    # Without a token, a page whose name leads to this machine must not get in.
    with Server(folder) as srv:
        r = Raw(srv.port)
        stray = block().replace(text("127.0.0.1"), text("evil.example"))
        r.send(frame(HEADERS, 4, 1, stray) + frame(DATA, 1, 1, ask("SELECT 1")))
        f = r.until(HEADERS, GOAWAY)
        check("a name that isn't this machine's", isinstance(f, tuple) and (f[0] == GOAWAY or f[1] & 1), f)
        r.close()


def main():
    with tempfile.TemporaryDirectory() as folder:
        tables = os.path.join(folder, "tables")
        os.mkdir(tables)
        with Server(tables) as srv:
            with_pyarrow(srv)
            with_adbc(srv)
        lines(tables)
        logins(folder)
        over_tls(tables)
        settings(tables)
        hostile(tables)
    print("flight.py: " + ("ALL PASSED" if failed == 0 else f"{failed} WRONG"))
    sys.exit(failed != 0)


if __name__ == "__main__":
    main()
