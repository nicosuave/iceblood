"""Checks --query-timeout and --max-result across HTTP, streaming, transactions, MCP, PostgreSQL and Arrow Flight.

Usage: python3 tests/server/query_limits.py ICEBLOOD_BINARY
"""
import http.client, json, os, shutil, socket, struct, subprocess, sys, tempfile, threading, time
import pyarrow as pa
import pyarrow.flight as fl

BIN = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.environ["ICEBLOOD"])
LONG = "SELECT count(*) FROM range(100000000000) t(a) WHERE (a * 7 + 3) % 11 = 4"
META, NOW = "io.modelcontextprotocol/", "2026-07-28"
TASKS = META + "tasks"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, *args, folder=None, temp=None, pg=False, flight=False):
        self.own_folder = folder is None
        self.own_temp = temp is None
        self.folder = folder or tempfile.mkdtemp(prefix="qlim-dir-")
        self.temp = temp or tempfile.mkdtemp(prefix="qlim-tmp-")
        self.port = free_port()
        self.pg_port = free_port() if pg else None
        self.flight_port = free_port() if flight else None
        cmd = [BIN, "serve", "--no-init", "--folder", self.folder, "--temp", self.temp, "--listen", f"127.0.0.1:{self.port}"]
        if self.pg_port:
            cmd += ["--pg-listen", f"127.0.0.1:{self.pg_port}"]
        if self.flight_port:
            cmd += ["--flight-listen", f"127.0.0.1:{self.flight_port}"]
        cmd += list(args)
        env = {k: v for k, v in os.environ.items() if k != "ICEBLOOD_TOKEN"}
        self.log = tempfile.TemporaryFile()
        self.p = subprocess.Popen(cmd, env=env, stdout=self.log, stderr=self.log)
        end = time.monotonic() + 20
        while time.monotonic() < end:
            if self.p.poll() is not None:
                raise RuntimeError("server exited early:\n" + self.said())
            try:
                socket.create_connection(("127.0.0.1", self.port), 1).close()
                if self.pg_port:
                    socket.create_connection(("127.0.0.1", self.pg_port), 1).close()
                if self.flight_port:
                    socket.create_connection(("127.0.0.1", self.flight_port), 1).close()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("server did not start:\n" + self.said())

    def said(self):
        self.log.seek(0)
        return self.log.read().decode(errors="replace")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.p.terminate()
        try:
            self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait(5)
        self.log.close()
        if self.own_folder:
            shutil.rmtree(self.folder, ignore_errors=True)
        if self.own_temp:
            shutil.rmtree(self.temp, ignore_errors=True)


def http_ask(port, method, path, body=None, timeout=30, **headers):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request(method, path, body.encode() if isinstance(body, str) else body, headers)
        r = c.getresponse()
        data = r.read()
        return r.status, dict(r.getheaders()), data
    finally:
        c.close()


def http_table(port, sql, **headers):
    st, _, data = http_ask(port, "POST", "/v1/query", sql, **headers)
    assert st == 200, (st, data[:400])
    return pa.ipc.open_stream(data).read_all()


def http_rows(port, sql, **headers):
    return http_table(port, sql, **headers).to_pylist()


def http_error(port, sql, **headers):
    st, _, data = http_ask(port, "POST", "/v1/query", sql, **headers)
    return st, json.loads(data)["error"]


def query_state(port, qid):
    st, _, data = http_ask(port, "GET", f"/v1/query/{qid}")
    assert st == 200, (st, data[:400])
    return json.loads(data)


def dir_bytes(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


# Minimal PostgreSQL v3 wire helper (no external driver dependency).
def pg_connect(port):
    s = socket.create_connection(("127.0.0.1", port), timeout=30)
    params = b"user\x00test\x00database\x00test\x00\x00"
    s.sendall(struct.pack("!II", 8 + len(params), 196608) + params)
    pg_read_until_rfq(s)
    return s


def pg_recv_exact(s, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise EOFError("pg connection closed")
        buf.extend(chunk)
    return bytes(buf)


def pg_read_until_rfq(s):
    msgs = []
    while True:
        tag = pg_recv_exact(s, 1)
        length = struct.unpack("!I", pg_recv_exact(s, 4))[0]
        payload = pg_recv_exact(s, length - 4)
        msgs.append((tag, payload))
        if tag == b"Z":
            return msgs


def pg_query(s, sql):
    body = sql.encode() + b"\x00"
    s.sendall(b"Q" + struct.pack("!I", 4 + len(body)) + body)
    return pg_read_until_rfq(s)


def pg_error(msgs):
    for tag, payload in msgs:
        if tag == b"E":
            fields = {}
            i = 0
            while i < len(payload) and payload[i] != 0:
                code = chr(payload[i])
                end = payload.index(0, i + 1)
                fields[code] = payload[i + 1:end].decode()
                i = end + 1
            return fields.get("C"), fields.get("M")
    return None, None


def pg_rows(msgs):
    out = []
    for tag, payload in msgs:
        if tag == b"D":
            ncols = struct.unpack("!H", payload[:2])[0]
            pos = 2
            row = []
            for _ in range(ncols):
                n = struct.unpack("!i", payload[pos:pos + 4])[0]
                pos += 4
                if n < 0:
                    row.append(None)
                else:
                    row.append(payload[pos:pos + n].decode())
                    pos += n
            out.append(row)
    return out


def mcp_post(port, method, params=None, tasks=False):
    params = params or {}
    caps = {"extensions": {TASKS: {}}} if tasks else {}
    full = {**params, "_meta": {META + "protocolVersion": NOW, META + "clientCapabilities": caps}}
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": full})
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": NOW,
        "Mcp-Method": method,
    }
    name = params.get("name") or params.get("uri") or params.get("taskId")
    if name:
        headers["Mcp-Name"] = name
    st, _, raw = http_ask(port, "POST", "/mcp", body, timeout=30, **headers)
    text = raw.decode()
    events = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]
    return st, (events[-1] if events else json.loads(text))


def test_cli_validation():
    d = tempfile.mkdtemp(prefix="qlim-cli-")
    try:
        for flag, val in [("--query-timeout", "0"), ("--query-timeout", "86401"), ("--query-timeout", "abc"), ("--max-result", "0"), ("--max-result", "abc")]:
            r = subprocess.run([BIN, "serve", "--no-init", "--folder", d, "--listen", f"127.0.0.1:{free_port()}", flag, val], capture_output=True, text=True, timeout=10)
            assert r.returncode != 0, (flag, val, r.returncode)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("ok    cli validation", flush=True)


def test_query_timeout_and_queue():
    # Long query ends within 2 s of --query-timeout, next query runs at once, waiting time doesn't count.
    with Server("--queries", "1", "--trials", "0", "--query-timeout", "2", "--allow-writes") as srv:
        # Fast query untouched.
        assert http_rows(srv.port, "SELECT 42 AS x") == [{"x": 42}]

        # Long query ends within 2 s of the 2 s limit, and server runs the next one at once.
        t0 = time.monotonic()
        st, err = http_error(srv.port, LONG, **{"Iceblood-Query-Id": "long1"})
        took = time.monotonic() - t0
        assert st == 499 and err["sqlstate"] == "57014" and err["message"] == "the query ran longer than --query-timeout", (st, err)
        assert 1.5 <= took <= 4.0, f"timeout took {took:.2f}s"

        t1 = time.monotonic()
        assert http_rows(srv.port, "SELECT 1 AS ok") == [{"ok": 1}]
        assert time.monotonic() - t1 < 1.0

        # Waiting time does not count: --queries 1, two long queries hold the slot for ~4 s (> --query-timeout 2 s),
        # while the waiting fast query arrives at 0.2 s, waits ~3.8 s (> 2 s limit), and still succeeds.
        res1, res2, res3 = [], [], []
        t_wait_start = time.monotonic()
        th1 = threading.Thread(target=lambda: res1.append(http_error(srv.port, LONG)))
        th1.start()
        time.sleep(0.1)
        th2 = threading.Thread(target=lambda: res2.append(http_error(srv.port, LONG)))
        th2.start()
        time.sleep(0.1)
        th3 = threading.Thread(target=lambda: res3.append((http_rows(srv.port, "SELECT 1 AS ok"), time.monotonic() - t_wait_start)))
        th3.start()
        th1.join(15)
        th2.join(15)
        th3.join(15)
        assert res1 and res1[0][0] == 499 and res1[0][1]["sqlstate"] == "57014", res1
        assert res2 and res2[0][0] == 499 and res2[0][1]["sqlstate"] == "57014", res2
        assert res3 and res3[0][0] == [{"ok": 1}] and res3[0][1] > 2.5, f"waiting client failed or did not wait: {res3}"

        # An INSERT that commits is not reported as cancelled; a slow INSERT is stopped before committing.
        http_rows(srv.port, "CREATE TABLE ins (id BIGINT, v VARCHAR)")
        st, _, data = http_ask(srv.port, "POST", "/v1/query", "INSERT INTO ins SELECT range, 'v' || range FROM range(2000)")
        assert st == 200, (st, data[:300])
        assert http_rows(srv.port, "SELECT count(*) AS c FROM ins") == [{"c": 2000}]
        st, err = http_error(srv.port, "INSERT INTO ins SELECT a, 'x' FROM range(100000000000) t(a) WHERE (a * 7 + 3) % 11 = 4")
        assert st == 499 and err["sqlstate"] == "57014", (st, err)
        assert http_rows(srv.port, "SELECT count(*) AS c FROM ins") == [{"c": 2000}]

        # A statement inside a transaction is stopped by --query-timeout; transaction rolls back cleanly.
        st, _, tx_body = http_ask(srv.port, "POST", "/v1/transaction")
        assert st == 200, tx_body
        tx_id = json.loads(tx_body)["id"]
        st, err = http_error(srv.port, LONG, **{"Iceblood-Transaction": tx_id})
        assert st == 499 and err["sqlstate"] == "57014" and err["message"] == "the query ran longer than --query-timeout", (st, err)
        st, _, _ = http_ask(srv.port, "POST", "/v1/transaction/rollback", **{"Iceblood-Transaction": tx_id})
        assert st == 200
        assert http_rows(srv.port, "SELECT 7 AS x") == [{"x": 7}]

        # Equal queries (twins) share one run and one clock: if leader leaves, shared run still times out.
        twin_res = []
        c_lead = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=15)
        c_lead.request("POST", "/v1/query", LONG.encode(), {"Iceblood-Query-Id": "twin0"})
        time.sleep(0.2)
        t_twin = threading.Thread(target=lambda: twin_res.append(http_error(srv.port, LONG, **{"Iceblood-Query-Id": "twin1"})))
        t_twin.start()
        time.sleep(0.2)
        # Leader disconnects; twin1 keeps the shared run going until the timeout stops it, then runs/fails cleanly.
        c_lead.close()
        t_twin.join(15)
        assert twin_res and twin_res[0][0] == 499 and twin_res[0][1]["sqlstate"] == "57014", twin_res
        assert http_rows(srv.port, "SELECT 8 AS x") == [{"x": 8}]
    print("ok    query-timeout, waiting, insert, transaction, twins", flush=True)

    # Trial run (--trials 1): a long query stopped by its 0.5 s trial starts a fresh --query-timeout clock on its real run.
    with Server("--queries", "1", "--trials", "1", "--query-timeout", "2") as srv:
        r_hold, r_try = [], []
        th_hold = threading.Thread(target=lambda: r_hold.append(http_error(srv.port, LONG)))
        th_hold.start()
        time.sleep(0.2)
        t_try_start = time.monotonic()
        # Different SQL text from LONG so it doesn't join twins; fails its 0.5 s trial, waits ~1.8 s, then runs for ~2 s.
        long2 = "SELECT count(*) FROM range(100000000000) t(a) WHERE (a * 13 + 5) % 17 = 2"
        th_try = threading.Thread(target=lambda: r_try.append((http_error(srv.port, long2), time.monotonic() - t_try_start)))
        th_try.start()
        th_hold.join(15)
        th_try.join(15)
        assert r_hold and r_hold[0][0] == 499 and r_hold[0][1]["sqlstate"] == "57014", r_hold
        assert r_try and r_try[0][0][0] == 499 and r_try[0][0][1]["sqlstate"] == "57014", r_try
        # Must have waited for th_hold (~1.8 s) and then run a fresh ~2 s clock (total > 3.2 s).
        assert r_try[0][1] > 3.2, f"trial rerun did not get a fresh clock: {r_try[0][1]:.2f}s"
    print("ok    trial run starts fresh clock", flush=True)


def test_streamed_and_max_result():
    # Streamed late error (timeout & max-result), 413 before rows, compressed & multi-stream, and bounded --temp.
    temp_dir = tempfile.mkdtemp(prefix="qlim-spill-")
    try:
        with Server("--queries", "2", "--trials", "0", "--max-result", "5", "--memory", "32", temp=temp_dir) as srv:
            # Fast small query untouched.
            assert http_rows(srv.port, "SELECT range AS a FROM range(100)")[0] == {"a": 0}

            # Small buffered result just over 5 MB (ORDER BY prevents streaming) -> HTTP 413 before any row.
            st, err = http_error(srv.port, "SELECT range AS a, repeat('x', 500) AS s FROM range(15000) ORDER BY a")
            assert st == 413 and err["sqlstate"] == "54000" and err["message"] == "the result is larger than --max-result", (st, err)

            # Compression does not bypass --max-result (counted as uncompressed Arrow buffers).
            st, err = http_error(
                srv.port,
                "SELECT range AS a, repeat('x', 500) AS s FROM range(15000) ORDER BY a",
                Accept='application/vnd.apache.arrow.stream; codecs="zstd"',
            )
            assert st == 413 and err["sqlstate"] == "54000", (st, err)

            # Streamed query exceeding --max-result: client sees an error (never a silently short result)
            # and --temp does not grow beyond the limit by more than 100 MB.
            peak = [0]
            stop_watch = threading.Event()

            def watch_temp():
                while not stop_watch.is_set():
                    peak[0] = max(peak[0], dir_bytes(temp_dir))
                    time.sleep(0.02)

            wt = threading.Thread(target=watch_temp, daemon=True)
            wt.start()
            try:
                # 1) Streamed query of ~400 MB uncompressed (with 2 streams) stops early without filling --temp.
                c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=30)
                c.request(
                    "POST",
                    "/v1/query",
                    b"SELECT range AS a, repeat('x', 500) AS s FROM range(800000)",
                    {"Iceblood-Query-Id": "bigstream", "Iceblood-Max-Streams": "2"},
                )
                r = c.getresponse()
                if r.status == 413:
                    err = json.loads(r.read())["error"]
                    assert err["sqlstate"] == "54000" and err["message"] == "the result is larger than --max-result", err
                else:
                    assert r.status == 200, r.status
                    failed = False
                    try:
                        pa.ipc.open_stream(r).read_all()
                    except Exception:
                        failed = True
                    assert failed, "streamed result over --max-result must fail rather than return a short table"
                    info = query_state(srv.port, "bigstream")
                    assert info["state"] == "failed" and info["error"]["sqlstate"] == "54000" and info["error"]["message"] == "the result is larger than --max-result", info
                c.close()

                # 2) Non-streaming ORDER BY of ~400 MB stops early without filling --temp.
                st, err = http_error(srv.port, "SELECT range AS a, repeat('x', 500) AS s FROM range(800000) ORDER BY a")
                assert st == 413 and err["sqlstate"] == "54000" and err["message"] == "the result is larger than --max-result", (st, err)
            finally:
                stop_watch.set()
                wt.join(5)

            assert peak[0] < (5 + 100) * 1_000_000, f"--temp grew to {peak[0] / 1e6:.1f} MB"
            # Server still healthy immediately after.
            assert http_rows(srv.port, "SELECT 9 AS ok") == [{"ok": 9}]

        # Late --max-result error AFTER rows were streamed: scan a table so rows stream as 200, then cross 20 MB mid-stream.
        with Server("--queries", "2", "--trials", "0", "--max-result", "20", "--memory", "32", "--allow-writes") as srv:
            http_rows(srv.port, "CREATE TABLE big_t AS SELECT (range % 1000000)::INTEGER AS a, repeat('y', 200) AS s FROM range(250000)")
            c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=30)
            c.request(
                "POST",
                "/v1/query",
                b"SELECT a, s FROM big_t",
                {"Iceblood-Query-Id": "latestream"},
            )
            r = c.getresponse()
            if r.status == 413:
                # The limit was crossed before the first batch went out.
                err = json.loads(r.read())["error"]
                assert err["sqlstate"] == "54000" and err["message"] == "the result is larger than --max-result", err
            else:
                assert r.status == 200 and r.getheader("Iceblood-Rows") is None, (r.status, r.getheaders())
                failed = False
                try:
                    raw = r.read()
                    if not raw.endswith(b"\xff\xff\xff\xff\x00\x00\x00\x00"):
                        failed = True
                except (http.client.IncompleteRead, OSError, http.client.HTTPException) as e:
                    failed = True
                    if isinstance(e, http.client.IncompleteRead):
                        assert not e.partial.endswith(b"\xff\xff\xff\xff\x00\x00\x00\x00")
                assert failed, "streamed result crossing --max-result mid-stream must fail rather than return a short table"
            info = query_state(srv.port, "latestream")
            assert info["state"] == "failed" and info["error"]["sqlstate"] == "54000" and info["error"]["message"] == "the result is larger than --max-result", info
            c.close()

        # Late --query-timeout error AFTER rows were streamed: scan a table so rows stream as 200, then timeout strikes mid-stream. A busy machine
        # needs more than a second for the first rows.
        with Server("--queries", "2", "--trials", "0", "--query-timeout", "4", "--allow-writes") as srv:
            http_rows(srv.port, "CREATE TABLE stream_t AS SELECT (range % 1000000)::INTEGER AS a, repeat('y', 250) AS s FROM range(120000)")
            # First branch streams batches immediately; second branch joins on a constant key so it runs > 4 s.
            sql = (
                "SELECT a, s FROM stream_t "
                "UNION ALL "
                "SELECT x.a, x.s FROM stream_t x JOIN stream_t y ON x.a % 2 = y.a % 2 WHERE hash(x.a * 31 + y.a) % 1000000007 = 4"
            )
            c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=30)
            c.request("POST", "/v1/query", sql.encode(), {"Iceblood-Query-Id": "streamto"})
            r = c.getresponse()
            assert r.status == 200 and r.getheader("Iceblood-Rows") is None, (r.status, r.getheaders())
            failed = False
            try:
                raw = r.read()
                if not raw.endswith(b"\xff\xff\xff\xff\x00\x00\x00\x00"):
                    failed = True
            except (http.client.IncompleteRead, OSError, http.client.HTTPException) as e:
                failed = True
                if isinstance(e, http.client.IncompleteRead):
                    assert not e.partial.endswith(b"\xff\xff\xff\xff\x00\x00\x00\x00")
            assert failed, f"streamed query timed out must fail rather than return a silently short result (state={query_state(srv.port, 'streamto')})"
            info = query_state(srv.port, "streamto")
            assert info["error"]["sqlstate"] == "57014" and info["error"]["message"] == "the query ran longer than --query-timeout", info
            c.close()
            assert http_rows(srv.port, "SELECT 1 AS ok") == [{"ok": 1}]
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
    print("ok    streamed late errors and --max-result", flush=True)


def test_mcp_task_timeout():
    # MCP turns a call into a background task after 5 s; --query-timeout 7 stops the running task after it returned.
    with Server("--queries", "2", "--trials", "0", "--query-timeout", "7") as srv:
        t0 = time.monotonic()
        st, resp = mcp_post(srv.port, "tools/call", {"name": "query", "arguments": {"sql": LONG}}, tasks=True)
        assert st == 200, (st, resp)
        res = resp["result"]
        assert res.get("resultType") == "task" and res.get("status") == "working", resp
        task_id = res["taskId"]

        deadline = t0 + 12.0
        final = None
        while time.monotonic() < deadline:
            st, g = mcp_post(srv.port, "tasks/get", {"taskId": task_id}, tasks=True)
            assert st == 200, (st, g)
            if g["result"].get("status") != "working":
                final = g["result"]
                break
            time.sleep(0.2)
        assert final is not None, "MCP task was not stopped by --query-timeout"
        text = json.dumps(final)
        assert "the query ran longer than --query-timeout" in text and "57014" in text, final
        assert http_rows(srv.port, "SELECT 1 AS ok") == [{"ok": 1}]
    print("ok    mcp task timeout", flush=True)


def test_pg_and_flight():
    with Server("--queries", "2", "--trials", "0", "--query-timeout", "2", "--max-result", "2", pg=True, flight=True) as srv:
        # PostgreSQL: --query-timeout when statement_timeout is 0.
        s = pg_connect(srv.pg_port)
        try:
            assert pg_rows(pg_query(s, "SELECT 1")) == [["1"]]
            t0 = time.monotonic()
            code, msg = pg_error(pg_query(s, LONG))
            took = time.monotonic() - t0
            assert code == "57014" and msg == "canceling statement due to statement timeout", (code, msg)
            assert 1.5 <= took <= 4.0, f"pg query-timeout took {took:.2f}s"
            assert pg_rows(pg_query(s, "SELECT 2")) == [["2"]]

            # Smaller of statement_timeout and --query-timeout wins: 500ms < 2s.
            pg_query(s, "SET statement_timeout = '500ms'")
            t0 = time.monotonic()
            code, msg = pg_error(pg_query(s, LONG))
            took = time.monotonic() - t0
            assert code == "57014" and msg == "canceling statement due to statement timeout", (code, msg)
            assert took < 1.5, f"pg statement_timeout 500ms took {took:.2f}s"

            # Smaller wins the other way: 10s > 2s -> stops at ~2s.
            pg_query(s, "SET statement_timeout = '10000ms'")
            t0 = time.monotonic()
            code, msg = pg_error(pg_query(s, LONG))
            took = time.monotonic() - t0
            assert code == "57014" and msg == "canceling statement due to statement timeout", (code, msg)
            assert 1.5 <= took <= 4.0, f"pg smaller-wins took {took:.2f}s"
            pg_query(s, "SET statement_timeout = '0'")

            # PostgreSQL obeys --max-result.
            code, msg = pg_error(pg_query(s, "SELECT range AS a, repeat('x', 500) AS s FROM range(20000)"))
            assert code == "54000" and msg == "the result is larger than --max-result", (code, msg)
            assert pg_rows(pg_query(s, "SELECT 3")) == [["3"]]
        finally:
            s.close()

        # Arrow Flight obeys --query-timeout and --max-result.
        client = fl.FlightClient(f"grpc://127.0.0.1:{srv.flight_port}")
        try:
            # Query timeout on Flight.
            info = client.get_flight_info(fl.FlightDescriptor.for_command(LONG.encode()))
            t0 = time.monotonic()
            got_err = None
            try:
                client.do_get(info.endpoints[0].ticket).read_all()
            except (Exception, KeyboardInterrupt) as e:
                got_err = e
            took = time.monotonic() - t0
            assert got_err is not None, "Flight query should have timed out"
            assert isinstance(got_err, (fl.FlightCancelledError, KeyboardInterrupt)) or "CANCELLED" in str(got_err).upper(), (type(got_err), got_err)
            assert "the query ran longer than --query-timeout" in str(got_err), got_err
            assert 1.5 <= took <= 4.0, f"flight timeout took {took:.2f}s"

            # Max result on Flight.
            big_sql = "SELECT range AS a, repeat('x', 500) AS s FROM range(50000)"
            info = client.get_flight_info(fl.FlightDescriptor.for_command(big_sql.encode()))
            got_err = None
            try:
                client.do_get(info.endpoints[0].ticket).read_all()
            except (Exception, KeyboardInterrupt) as e:
                got_err = e
            assert got_err is not None and "the result is larger than --max-result" in str(got_err), (type(got_err), got_err)
        finally:
            client.close()
    print("ok    postgresql and flight", flush=True)


def test_max_result_under_limit():
    # With --max-result 1 (1,000,000 bytes) on one engine, results just under the limit must pass.
    with Server("--queries", "1", "--trials", "0", "--max-result", "1", "--allow-writes") as srv:
        # 8,000 rows: `id, s` is ~864 KB (< 1 MB), while `big` is ~3.23 MB (> 1 MB).
        http_rows(
            srv.port,
            "CREATE TABLE small_t AS "
            "SELECT range::INTEGER AS id, repeat('a', 400) AS big, repeat('b', 100) AS s FROM range(8000)",
        )

        # (a) ORDER BY x OFFSET n without LIMIT where rows before OFFSET exceed --max-result (~2.45 MB),
        #     but the remaining 2,000 rows leaving the statement are ~816 KB (< 1 MB).
        t = http_table(srv.port, "SELECT id, big FROM small_t ORDER BY id OFFSET 6000")
        assert t.num_rows == 2000 and t.column("id")[0].as_py() == 6000 and t.column("id")[-1].as_py() == 7999, t.num_rows
        st, err = http_error(srv.port, "SELECT id, big FROM small_t ORDER BY id OFFSET 5000")
        assert st == 413 and err["sqlstate"] == "54000", (st, err)

        # (b) Sort key not in the select list: `big` is ~3.23 MB, output `id, s` is ~864 KB (< 1 MB).
        t = http_table(srv.port, "SELECT id, s FROM small_t ORDER BY big, id")
        assert t.num_rows == 8000 and t.column("id")[0].as_py() == 0 and t.column("id")[-1].as_py() == 7999, t.num_rows
        t = http_table(srv.port, "SELECT id, s FROM small_t ORDER BY big || lpad(id::VARCHAR, 6, '0')")
        assert t.num_rows == 8000 and t.column("id")[0].as_py() == 0 and t.column("id")[-1].as_py() == 7999, t.num_rows

        # (c) UNION ALL of several branches: 3 branches total ~842 KB (table scans) and ~874 KB (range).
        union_scan = (
            "SELECT id, s FROM small_t WHERE id < 2600 "
            "UNION ALL SELECT id, s FROM small_t WHERE id >= 2600 AND id < 5200 "
            "UNION ALL SELECT id, s FROM small_t WHERE id >= 5200 AND id < 7800"
        )
        t = http_table(srv.port, union_scan)
        assert t.num_rows == 7800, t.num_rows
        union_range = (
            "SELECT range::BIGINT AS a, repeat('c', 100) AS s FROM range(2600) "
            "UNION ALL SELECT range::BIGINT AS a, repeat('c', 100) AS s FROM range(2600) "
            "UNION ALL SELECT range::BIGINT AS a, repeat('c', 100) AS s FROM range(2600)"
        )
        t = http_table(srv.port, union_range)
        assert t.num_rows == 7800, t.num_rows
        # Adding a fourth branch crosses 1 MB (~1.12 MB) and must fail.
        st, err = http_error(
            srv.port,
            union_scan + " UNION ALL SELECT id, s FROM small_t WHERE id < 2600",
        )
        assert st == 413 and err["sqlstate"] == "54000", (st, err)

        # (d) DISTINCT and GROUP BY whose input (~16.2 MB) is far larger than the result (~810-870 KB).
        t = http_table(
            srv.port,
            "SELECT DISTINCT (range % 7500)::INTEGER AS k, repeat('d', 100) AS s FROM range(150000)",
        )
        assert t.num_rows == 7500, t.num_rows
        t = http_table(
            srv.port,
            "SELECT (range % 7500)::INTEGER AS k, max(repeat('d', 100)) AS s, count(*) AS c FROM range(150000) GROUP BY 1",
        )
        assert t.num_rows == 7500, t.num_rows
        http_rows(
            srv.port,
            "CREATE TABLE dup_t AS SELECT (range % 7500)::INTEGER AS k, repeat('d', 100) AS s FROM range(60000)",
        )
        t = http_table(srv.port, "SELECT DISTINCT k, s FROM dup_t")
        assert t.num_rows == 7500, t.num_rows
        t = http_table(srv.port, "SELECT k, max(s) AS s, count(*) AS c FROM dup_t GROUP BY k")
        assert t.num_rows == 7500, t.num_rows

        # (e) Same query run three times on one engine: counters start over each run (3 x 864 KB > 1 MB).
        for _ in range(3):
            t = http_table(srv.port, "SELECT id, s FROM small_t")
            assert t.num_rows == 8000, t.num_rows
        for _ in range(3):
            t = http_table(srv.port, "SELECT id, s FROM small_t ORDER BY id")
            assert t.num_rows == 8000, t.num_rows
    print("ok    max-result just under limit", flush=True)


test_cli_validation()
test_query_timeout_and_queue()
test_streamed_and_max_result()
test_max_result_under_limit()
test_mcp_task_timeout()
test_pg_and_flight()
print("all passed", flush=True)
