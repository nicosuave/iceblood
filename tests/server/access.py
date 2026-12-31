"""End-to-end checks for table-level access rules (`--auth-config` `access`) across HTTP, MCP, PostgreSQL wire, and Arrow Flight.

Usage: python3 tests/server/access.py /path/to/iceblood
"""
import atexit, base64, concurrent.futures, hashlib, hmac, http.client, json, os, socket, struct, subprocess, sys, tempfile, time
import pyarrow as pa
import pyarrow.flight as fl

BIN = os.path.abspath(sys.argv[1])
failed = 0


def check(what, ok, got=""):
    global failed
    if not ok:
        failed += 1
    print(("ok    " if ok else "WRONG ") + what + ("" if ok else f": {str(got)[:600]}"), flush=True)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http_req(port, method, path, headers=None, body=b""):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    conn.request(method, path, body=body, headers=headers or {})
    resp = conn.getresponse()
    data = resp.read()
    hdrs = dict(resp.getheaders())
    conn.close()
    return resp.status, hdrs, data


def http_query(port, token, sql, extra_headers=None):
    hdrs = {"Authorization": f"Bearer {token}", "Content-Type": "text/plain"}
    if extra_headers:
        hdrs.update(extra_headers)
    status, rh, data = http_req(port, "POST", "/v1/query", hdrs, sql.encode())
    err = None
    if status >= 400:
        try:
            err = json.loads(data.decode()).get("error", {})
        except Exception:
            err = {"raw": data.decode(errors="replace")}
    return status, rh, data, err


def http_schema(port, token, sql):
    hdrs = {"Authorization": f"Bearer {token}", "Content-Type": "text/plain"}
    status, _, data = http_req(port, "POST", "/v1/schema", hdrs, sql.encode())
    err = None
    if status >= 400:
        try:
            err = json.loads(data.decode()).get("error", {})
        except Exception:
            err = {"raw": data.decode(errors="replace")}
    return status, err


def http_tables(port, token, namespace=None):
    path = "/v1/tables" + (f"?namespace={namespace}" if namespace else "")
    status, _, data = http_req(port, "GET", path, {"Authorization": f"Bearer {token}"})
    return status, json.loads(data.decode()) if status == 200 else data.decode(errors="replace")


def mcp_call(port, token, tool, arguments):
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }
    hdrs = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    status, _, data = http_req(port, "POST", "/mcp", hdrs, json.dumps(payload).encode())
    body = json.loads(data.decode()) if data else {}
    res = body.get("result", {})
    is_err = bool(res.get("isError")) or "error" in body
    text = ""
    if res.get("content"):
        text = res["content"][0].get("text", "")
    elif "error" in body:
        text = json.dumps(body["error"])
    return status, is_err, text


# ---- Minimal stdlib PostgreSQL v3 + SCRAM-SHA-256 client ----

class PgConn:
    def __init__(self, port, user, password):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=15)
        self.buf = bytearray()
        self._startup(user, password)

    def close(self):
        try:
            self.sock.sendall(b"X" + struct.pack("!I", 4))
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass

    def _read_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise EOFError("PG server closed connection")
            self.buf.extend(chunk)
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def _read_msg(self):
        head = self._read_exact(5)
        mtype = chr(head[0])
        length = struct.unpack("!I", head[1:5])[0]
        payload = self._read_exact(length - 4)
        return mtype, payload

    def _send(self, mtype, payload=b""):
        self.sock.sendall(mtype.encode() + struct.pack("!I", len(payload) + 4) + payload)

    def _parse_error(self, payload):
        fields = {}
        i = 0
        while i < len(payload) and payload[i] != 0:
            code = chr(payload[i])
            end = payload.index(0, i + 1)
            fields[code] = payload[i + 1:end].decode(errors="replace")
            i = end + 1
        return {"sqlstate": fields.get("C", ""), "message": fields.get("M", "")}

    def _startup(self, user, password):
        params = b"user\x00" + user.encode() + b"\x00database\x00iceberg\x00\x00"
        self.sock.sendall(struct.pack("!II", len(params) + 8, 196608) + params)
        while True:
            t, p = self._read_msg()
            if t == "R":
                auth_type = struct.unpack("!I", p[:4])[0]
                if auth_type == 0:
                    continue
                if auth_type == 10:  # SASL
                    nonce = base64.b64encode(os.urandom(18)).decode()
                    c_first_bare = f"n=,r={nonce}"
                    c_first = ("n,," + c_first_bare).encode()
                    mech = b"SCRAM-SHA-256\x00"
                    self._send("p", mech + struct.pack("!I", len(c_first)) + c_first)
                    t2, p2 = self._read_msg()
                    assert t2 == "R" and struct.unpack("!I", p2[:4])[0] == 11, (t2, p2)
                    s_first = p2[4:].decode()
                    parts = dict(kv.split("=", 1) for kv in s_first.split(","))
                    s_nonce = parts["r"]
                    salt = base64.b64decode(parts["s"])
                    iters = int(parts["i"])
                    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iters)
                    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
                    stored_key = hashlib.sha256(client_key).digest()
                    c_final_no_proof = f"c=biws,r={s_nonce}"
                    auth_msg = f"{c_first_bare},{s_first},{c_final_no_proof}".encode()
                    client_sig = hmac.new(stored_key, auth_msg, hashlib.sha256).digest()
                    proof = bytes(a ^ b for a, b in zip(client_key, client_sig))
                    c_final = f"{c_final_no_proof},p={base64.b64encode(proof).decode()}".encode()
                    self._send("p", c_final)
                elif auth_type == 12:
                    continue
                else:
                    raise RuntimeError(f"unexpected PG auth type {auth_type}")
            elif t == "E":
                raise RuntimeError(f"PG auth failed: {self._parse_error(p)}")
            elif t == "Z":
                return

    def query(self, sql):
        self._send("Q", sql.encode() + b"\x00")
        rows = []
        err = None
        while True:
            t, p = self._read_msg()
            if t == "D":
                ncols = struct.unpack("!H", p[:2])[0]
                off = 2
                row = []
                for _ in range(ncols):
                    clen = struct.unpack("!i", p[off:off + 4])[0]
                    off += 4
                    if clen < 0:
                        row.append(None)
                    else:
                        row.append(p[off:off + clen].decode(errors="replace"))
                        off += clen
                rows.append(row)
            elif t == "E":
                err = self._parse_error(p)
            elif t == "Z":
                return rows, err

    def parse_describe(self, sql):
        # Parse(''), Describe('S', ''), Sync
        self._send("P", b"\x00" + sql.encode() + b"\x00" + struct.pack("!H", 0))
        self._send("D", b"S\x00")
        self._send("S", b"")
        err = None
        param_oids = []
        while True:
            t, p = self._read_msg()
            if t == "t":
                n = struct.unpack("!H", p[:2])[0]
                param_oids = [struct.unpack("!I", p[2 + 4 * i:6 + 4 * i])[0] for i in range(n)]
            elif t == "E":
                err = self._parse_error(p)
            elif t == "Z":
                return param_oids, err

    def exec_extended(self, sql):
        # Parse(''), Bind('', ''), Execute('', 0), Sync
        self._send("P", b"\x00" + sql.encode() + b"\x00" + struct.pack("!H", 0))
        self._send("B", b"\x00\x00" + struct.pack("!HHH", 0, 0, 0))
        self._send("E", b"\x00" + struct.pack("!I", 0))
        self._send("S", b"")
        rows = []
        tag = None
        err = None
        while True:
            t, p = self._read_msg()
            if t == "D":
                ncols = struct.unpack("!H", p[:2])[0]
                off = 2
                row = []
                for _ in range(ncols):
                    clen = struct.unpack("!i", p[off:off + 4])[0]
                    off += 4
                    if clen < 0:
                        row.append(None)
                    else:
                        row.append(p[off:off + clen].decode(errors="replace"))
                        off += clen
                rows.append(row)
            elif t == "C":
                tag = p.rstrip(b"\x00").decode(errors="replace")
            elif t == "E":
                err = self._parse_error(p)
            elif t == "Z":
                return rows, tag, err

    def copy_to_stdout(self, sql):
        self._send("Q", sql.encode() + b"\x00")
        chunks = []
        err = None
        while True:
            t, p = self._read_msg()
            if t == "d":
                chunks.append(p.decode(errors="replace"))
            elif t == "E":
                err = self._parse_error(p)
            elif t == "Z":
                return "".join(chunks), err


def wait_ready(port, token):
    for _ in range(100):
        try:
            st, _, _ = http_req(port, "GET", "/v1/server", {"Authorization": f"Bearer {token}"})
            if st == 200:
                return
        except Exception:
            pass
        time.sleep(0.05)
    raise RuntimeError("server did not become ready")


def flight_query(port, token, sql):
    c = fl.FlightClient(f"grpc://127.0.0.1:{port}", generic_options=[("grpc.use_local_subchannel_pool", 1)])
    opts = fl.FlightCallOptions(headers=[(b"authorization", f"Bearer {token}".encode())])
    try:
        info = c.get_flight_info(fl.FlightDescriptor.for_command(sql.encode()), opts)
        tbl = c.do_get(info.endpoints[0].ticket, opts).read_all()
        return tbl.to_pydict(), None
    except Exception as e:
        return None, str(e)
    finally:
        c.close()


def norm_missing(msg, actual, expected):
    return msg.replace(actual, expected).replace(actual.lower(), expected)


def run():
    tmp = tempfile.TemporaryDirectory()
    atexit.register(tmp.cleanup)
    folder = tmp.name
    data_dir = os.path.join(folder, "warehouse")
    os.makedirs(data_dir)
    ext_file = os.path.join(folder, "outside.csv")
    with open(ext_file, "w") as f:
        f.write("k,v\n1,secret_file\n")

    # 1. Seed warehouse tables, schemas, views, indexes, triggers, and snapshots.
    seed_sql = """
        CREATE TABLE a (id BIGINT, val VARCHAR);
        INSERT INTO a VALUES (1, 'a1'), (2, 'a2');
        INSERT INTO a VALUES (3, 'a3');
        CREATE INDEX idx_a ON a (id);

        CREATE TABLE b (id BIGINT, val VARCHAR);
        INSERT INTO b VALUES (1, 'b1');

        CREATE TABLE merge_ins (id BIGINT, val VARCHAR);
        INSERT INTO merge_ins VALUES (1, 'm1');
        CREATE TABLE merge_upd (id BIGINT, val VARCHAR);
        INSERT INTO merge_upd VALUES (1, 'u1');

        CREATE SCHEMA sales;
        CREATE TABLE sales.orders (id BIGINT, amt BIGINT);
        INSERT INTO sales.orders VALUES (10, 100), (20, 200);

        CREATE SCHEMA hr;
        CREATE TABLE hr.payroll (id BIGINT, salary BIGINT);
        INSERT INTO hr.payroll VALUES (1, 90000), (2, 120000);
        INSERT INTO hr.payroll VALUES (3, 150000);
        CREATE INDEX idx_pay ON hr.payroll (id);

        CREATE SCHEMA shared;
        CREATE TABLE shared.notes (id BIGINT, body VARCHAR);
        INSERT INTO shared.notes VALUES (1, 'n1');

        CREATE VIEW v_a AS SELECT id, val FROM a;
        CREATE VIEW v_secret AS SELECT id, salary FROM hr.payroll;
        CREATE VIEW v_join AS SELECT a.id, p.salary FROM a JOIN hr.payroll p ON a.id = p.id;
        CREATE MATERIALIZED VIEW mv_secret AS SELECT id, salary FROM hr.payroll;
        CREATE TABLE mv_owners (owner VARCHAR, secret BIGINT);
        INSERT INTO mv_owners VALUES ('alice', 101), ('carol', 202);
        CREATE VIEW v_mv_owner AS SELECT owner, secret FROM mv_owners;
        CREATE MATERIALIZED VIEW mv_owner_grace GRACE PERIOD INTERVAL '1 day' AS SELECT owner, secret FROM v_mv_owner;
    """
    subprocess.run([BIN, "--no-init", "--folder", data_dir, seed_sql], capture_output=True, text=True, check=True)

    # 2. Verify invalid auth configs are refused at startup with clear errors.
    def hp(pw):
        out = subprocess.run([BIN, "auth", "hash-password"], input=pw + "\n", capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

    alice_pw = hp("alice-pass-123")
    alice_ro_pw = hp("alice-ro-pass-123")
    bob_pw = hp("bob-pass-123")
    boss_pw = hp("boss-pass-123")

    bad_configs = [
        ("column masks rejected", {"api_keys": {"k_alice_1234567890": {"subject": "alice"}}, "access": [{"subject": "alice", "tables": ["iceberg.main.a"], "rights": ["select"], "masks": {"val": "hash"}}]}),
        ("row_filter rejected", {"api_keys": {"k_alice_1234567890": {"subject": "alice"}}, "access": [{"subject": "alice", "tables": ["iceberg.main.a"], "rights": ["select"], "row_filter": "id = 1"}]}),
        ("deny key rejected", {"api_keys": {"k_alice_1234567890": {"subject": "alice"}}, "access": [{"subject": "alice", "tables": ["iceberg.main.a"], "rights": ["select"], "deny": True}]}),
        ("unknown key rejected", {"api_keys": {"k_alice_1234567890": {"subject": "alice"}}, "access": [{"subject": "alice", "tables": ["iceberg.main.a"], "rights": ["select"], "bogus": 1}]}),
        ("short pattern rejected", {"api_keys": {"k_alice_1234567890": {"subject": "alice"}}, "access": [{"subject": "alice", "tables": ["a"], "rights": ["select"]}]}),
    ]
    for label, cfg_obj in bad_configs:
        p = os.path.join(folder, f"bad_{abs(hash(label))}.json")
        with open(p, "w") as f:
            json.dump(cfg_obj, f)
        r = subprocess.run(
            [BIN, "serve", "--no-init", "--folder", data_dir, "--auth-config", p, "--listen", f"127.0.0.1:{free_port()}"],
            capture_output=True, text=True, timeout=10,
        )
        check(f"startup refuses: {label}", r.returncode != 0 and len(r.stderr.strip()) > 0, (r.returncode, r.stderr))

    # 3. Start server with HTTP, MCP, PG wire, Flight, --allow-writes, --allow-paths, and access rules.
    http_port = free_port()
    pg_port = free_port()
    flight_port = free_port()
    alice_key = "ak_alice_access_key_0001"
    alice_ro_key = "ak_alice_ro_key_00000004"
    bob_key = "ak_bob_access_key_0002"
    carol_key = "ak_carol_access_key_0005"
    boss_key = "ak_boss_access_key_0003"
    static_tok = "static-root-admin-token"

    auth_cfg = {
        "api_keys": {
            alice_key: {"subject": "alice", "groups": ["eng"], "scopes": ["query:execute", "query:mutate", "transaction:manage"]},
            alice_ro_key: {"subject": "alice_ro", "groups": ["eng"], "scopes": ["query:execute"]},
            bob_key: {"subject": "bob", "groups": ["hrteam"], "scopes": ["query:execute", "query:mutate", "transaction:manage"]},
            carol_key: {"subject": "carol", "groups": ["eng"], "scopes": ["query:execute", "query:mutate", "transaction:manage"]},
            boss_key: {"subject": "boss", "admin": True},
        },
        "users": {
            "alice": {**alice_pw, "groups": ["eng"], "scopes": ["query:execute", "query:mutate", "transaction:manage"]},
            "alice_ro": {**alice_ro_pw, "groups": ["eng"], "scopes": ["query:execute"]},
            "bob": {**bob_pw, "groups": ["hrteam"], "scopes": ["query:execute", "query:mutate", "transaction:manage"]},
            "boss": {**boss_pw, "admin": True},
        },
        "access": [
            {"subject": "alice", "tables": ["iceberg.main.a", "iceberg.main.v_a", "iceberg.main.alice_copy"], "rights": ["select", "insert", "change", "own"]},
            {"subject": "alice_ro", "tables": ["iceberg.main.a"], "rights": ["select", "insert", "change", "own"]},
            {"group": "eng", "tables": ["iceberg.sales.*"], "rights": ["select"]},
            {"subject": "alice", "tables": ["iceberg.main.v_secret", "iceberg.main.v_join"], "rights": ["select"]},
            {"subject": "alice", "tables": ["iceberg.main.mv_secret"], "rights": ["select", "change"]},
            {"subject": "alice", "tables": ["iceberg.main.mv_owners", "iceberg.main.v_mv_owner", "iceberg.main.mv_owner_grace", "iceberg.main.mv_caller_bad"], "rights": ["select", "own"]},
            {"subject": "carol", "tables": ["iceberg.main.mv_owners", "iceberg.main.v_mv_owner", "iceberg.main.mv_owner_grace"], "rights": ["select"]},
            {"subject": "alice", "tables": ["iceberg.shared.notes"], "rights": ["insert"]},
            {"subject": "alice", "tables": ["iceberg.main.merge_ins"], "rights": ["select", "insert"]},
            {"subject": "alice", "tables": ["iceberg.main.merge_upd"], "rights": ["select", "change"]},
            {"group": "hrteam", "tables": ["iceberg.hr.*"], "rights": ["select", "insert", "change", "own"]},
        ],
    }
    cfg_path = os.path.join(folder, "auth.json")
    with open(cfg_path, "w") as f:
        json.dump(auth_cfg, f)

    env = dict(os.environ)
    env["ICEBLOOD_TOKEN"] = static_tok
    srv = subprocess.Popen(
        [
            BIN, "serve", "--no-init", "--allow-writes", "--allow-paths",
            "--folder", data_dir, "--auth-config", cfg_path,
            "--listen", f"127.0.0.1:{http_port}",
            "--pg-listen", f"127.0.0.1:{pg_port}",
            "--flight-listen", f"127.0.0.1:{flight_port}",
            "--queries", "4", "--workers", "2",
        ],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    atexit.register(lambda: (srv.terminate(), srv.wait(timeout=5)) if srv.poll() is None else None)
    wait_ready(http_port, static_tok)

    # Snapshot initial hr.payroll state via admin for later unchanged verification.
    st, _, _, _ = http_query(http_port, boss_key, "SELECT count(*) FROM hr.payroll")
    check("admin boss can read hr.payroll", st == 200, st)
    st, _, _, _ = http_query(http_port, static_tok, "SELECT count(*) FROM hr.payroll")
    check("ICEBLOOD_TOKEN can read hr.payroll", st == 200, st)

    # 4. Indistinguishability helper over HTTP: compare denied invisible table vs nonexistent table.
    def check_indistinguishable_http(label, token, denied_sql, missing_sql, denied_name, missing_name):
        s1, _, d1, e1 = http_query(http_port, token, denied_sql)
        s2, _, d2, e2 = http_query(http_port, token, missing_sql)
        m1 = (e1 or {}).get("message", "")
        m2 = (e2 or {}).get("message", "")
        same = (
            s1 == s2 == 404
            and (e1 or {}).get("sqlstate") == (e2 or {}).get("sqlstate") == "42P01"
            and norm_missing(m1, denied_name, "<T>") == norm_missing(m2, missing_name, "<T>")
            and "90000" not in d1.decode(errors="replace")
            and "120000" not in d1.decode(errors="replace")
        )
        check(f"HTTP indistinguishable: {label}", same, {"denied": (s1, e1), "missing": (s2, e2)})

    # 4a. Every way to name a table (reads)
    naming_pairs = [
        ("schema.table", "hr.payroll", "hr.no_such"),
        ("UPPER", "HR.PAYROLL", "HR.NO_SUCH"),
        ("catalog.schema.table", "iceberg.hr.payroll", "iceberg.hr.no_such"),
        ("CATALOG.SCHEMA.TABLE", "ICEBERG.HR.PAYROLL", "ICEBERG.HR.NO_SUCH"),
        ("quoted", '"hr"."payroll"', '"hr"."no_such"'),
    ]
    for kind, real_n, miss_n in naming_pairs:
        plain_r = real_n.replace('"', "")
        plain_m = miss_n.replace('"', "")
        check_indistinguishable_http(f"SELECT {kind}", alice_key, f"SELECT * FROM {real_n}", f"SELECT * FROM {miss_n}", plain_r, plain_m)

    # Allowed naming variations for alice on main.a and sales.orders
    for sql in [
        "SELECT count(*) FROM a",
        "SELECT count(*) FROM A",
        "SELECT count(*) FROM main.a",
        "SELECT count(*) FROM iceberg.a",
        "SELECT count(*) FROM iceberg.main.a",
        "SELECT count(*) FROM ICEBERG.MAIN.A",
        "SELECT count(*) FROM sales.orders",
        "SELECT count(*) FROM iceberg.sales.orders",
        "SELECT count(*) FROM v_a",
    ]:
        st, _, _, err = http_query(http_port, alice_key, sql)
        check(f"HTTP alice allowed: {sql}", st == 200, (st, err))

    # 4b. Every read statement kind on denied table (alice -> hr.payroll)
    read_shapes = [
        ("JOIN", "SELECT a.id FROM a JOIN hr.payroll p ON a.id = p.id", "SELECT a.id FROM a JOIN hr.no_such p ON a.id = p.id"),
        ("subquery", "SELECT * FROM a WHERE EXISTS (SELECT 1 FROM hr.payroll)", "SELECT * FROM a WHERE EXISTS (SELECT 1 FROM hr.no_such)"),
        ("CTE", "WITH c AS (SELECT * FROM hr.payroll) SELECT * FROM c", "WITH c AS (SELECT * FROM hr.no_such) SELECT * FROM c"),
        ("AT VERSION bogus", "SELECT * FROM hr.payroll AT (VERSION => 999999)", "SELECT * FROM hr.no_such AT (VERSION => 999999)"),
        ("metadata .snapshots", "SELECT * FROM hr.payroll.snapshots", "SELECT * FROM hr.no_such.snapshots"),
        ("metadata .files", "SELECT * FROM hr.payroll.files", "SELECT * FROM hr.no_such.files"),
        ("table_changes", "SELECT * FROM table_changes('hr.payroll')", "SELECT * FROM table_changes('hr.no_such')"),
        ("iceberg_snapshots", "SELECT * FROM iceberg_snapshots('hr.payroll')", "SELECT * FROM iceberg_snapshots('hr.no_such')"),
        ("iceberg_scan", "SELECT * FROM iceberg_scan('hr.payroll')", "SELECT * FROM iceberg_scan('hr.no_such')"),
        ("query()", "SELECT * FROM query('SELECT * FROM hr.payroll')", "SELECT * FROM query('SELECT * FROM hr.no_such')"),
        ("query_table()", "SELECT * FROM query_table('hr.payroll')", "SELECT * FROM query_table('hr.no_such')"),
        ("DESCRIBE", "DESCRIBE hr.payroll", "DESCRIBE hr.no_such"),
        ("SUMMARIZE", "SUMMARIZE hr.payroll", "SUMMARIZE hr.no_such"),
        ("EXPLAIN", "EXPLAIN SELECT * FROM hr.payroll", "EXPLAIN SELECT * FROM hr.no_such"),
        ("EXPLAIN ANALYZE", "EXPLAIN ANALYZE SELECT * FROM hr.payroll", "EXPLAIN ANALYZE SELECT * FROM hr.no_such"),
        ("SHOW INDEXES", "SHOW INDEXES FROM hr.payroll", "SHOW INDEXES FROM hr.no_such"),
        ("pragma_table_info", "SELECT * FROM pragma_table_info('hr.payroll')", "SELECT * FROM pragma_table_info('hr.no_such')"),
    ]
    for label, d_sql, m_sql in read_shapes:
        check_indistinguishable_http(label, alice_key, d_sql, m_sql, "hr.payroll", "hr.no_such")

    # View invoker rights: alice has `select` on v_secret and v_join, NOT on hr.payroll
    for vname in ["v_secret", "v_join"]:
        s1, _, d1, e1 = http_query(http_port, alice_key, f"SELECT * FROM {vname}")
        check(f"view invoker rights blocks alice on {vname}", s1 == 403 and (e1 or {}).get("sqlstate") == "42501" and not any(t in d1.decode(errors="replace") for t in ("90000", "payroll")), (s1, e1))

    # Bob has NO right on v_a -> indistinguishable from missing table
    check_indistinguishable_http("bob on view v_a", bob_key, "SELECT * FROM v_a", "SELECT * FROM no_such_view", "v_a", "no_such_view")

    # /v1/schema endpoint
    s1, e1 = http_schema(http_port, alice_key, "SELECT * FROM hr.payroll")
    s2, e2 = http_schema(http_port, alice_key, "SELECT * FROM hr.no_such")
    check("/v1/schema indistinguishable for denied vs missing", s1 == s2 == 404 and (e1 or {}).get("sqlstate") == "42P01", (s1, e1, s2, e2))

    # 4c. Write statement kinds on invisible table (alice -> hr.payroll)
    write_shapes = [
        ("INSERT VALUES", "INSERT INTO hr.payroll VALUES (99, 1)", "INSERT INTO hr.no_such VALUES (99, 1)"),
        ("INSERT OVERWRITE", "INSERT OVERWRITE hr.payroll SELECT 99, 1", "INSERT OVERWRITE hr.no_such SELECT 99, 1"),
        ("UPDATE", "UPDATE hr.payroll SET salary = 0", "UPDATE hr.no_such SET salary = 0"),
        ("DELETE", "DELETE FROM hr.payroll", "DELETE FROM hr.no_such"),
        ("TRUNCATE", "TRUNCATE hr.payroll", "TRUNCATE hr.no_such"),
        ("MERGE", "MERGE INTO hr.payroll t USING (SELECT 1 AS id, 0 AS salary) s ON t.id = s.id WHEN MATCHED THEN UPDATE SET salary = 0",
         "MERGE INTO hr.no_such t USING (SELECT 1 AS id, 0 AS salary) s ON t.id = s.id WHEN MATCHED THEN UPDATE SET salary = 0"),
        ("ALTER TABLE", "ALTER TABLE hr.payroll ADD COLUMN x BIGINT", "ALTER TABLE hr.no_such ADD COLUMN x BIGINT"),
        ("DROP TABLE", "DROP TABLE hr.payroll", "DROP TABLE hr.no_such"),
        ("DROP TABLE IF EXISTS", "DROP TABLE IF EXISTS hr.payroll", "DROP TABLE IF EXISTS hr.no_such"),
        ("CREATE TABLE", "CREATE TABLE hr.payroll (id BIGINT)", "CREATE TABLE hr.no_such (id BIGINT)"),
        ("CREATE INDEX", "CREATE INDEX idx_bad ON hr.payroll (id)", "CREATE INDEX idx_bad ON hr.no_such (id)"),
        ("CREATE TRIGGER", "CREATE TRIGGER trg_bad AFTER INSERT ON hr.payroll FOR EACH STATEMENT INSERT INTO a VALUES (9, 'x')",
         "CREATE TRIGGER trg_bad AFTER INSERT ON hr.no_such FOR EACH STATEMENT INSERT INTO a VALUES (9, 'x')"),
        ("COMMENT ON TABLE", "COMMENT ON TABLE hr.payroll IS 'x'", "COMMENT ON TABLE hr.no_such IS 'x'"),
        ("EXPLAIN UPDATE", "EXPLAIN UPDATE hr.payroll SET salary = 0", "EXPLAIN UPDATE hr.no_such SET salary = 0"),
    ]
    for label, d_sql, m_sql in write_shapes:
        check_indistinguishable_http(label, alice_key, d_sql, m_sql, "hr.payroll", "hr.no_such")

    # INSERT ... SELECT & CTAS from denied source
    check_indistinguishable_http("INSERT SELECT denied source", alice_key,
                                 "INSERT INTO a SELECT id, CAST(salary AS VARCHAR) FROM hr.payroll",
                                 "INSERT INTO a SELECT id, CAST(salary AS VARCHAR) FROM hr.no_such",
                                 "hr.payroll", "hr.no_such")
    check_indistinguishable_http("CTAS denied source", alice_key,
                                 "CREATE TABLE alice_copy AS SELECT * FROM hr.payroll",
                                 "CREATE TABLE alice_copy AS SELECT * FROM hr.no_such",
                                 "hr.payroll", "hr.no_such")

    # 4d. Fine-grained rights on visible tables (403 42501, not 404!)
    # alice has ONLY `insert` on shared.notes
    st, _, _, err = http_query(http_port, alice_key, "INSERT INTO shared.notes VALUES (2, 'from_alice')")
    check("alice insert-only succeeds on shared.notes", st == 200, (st, err))
    for label, sql in [
        ("SELECT on insert-only", "SELECT * FROM shared.notes"),
        ("UPDATE on insert-only", "UPDATE shared.notes SET body = 'x'"),
        ("DELETE on insert-only", "DELETE FROM shared.notes"),
        ("TRUNCATE on insert-only", "TRUNCATE shared.notes"),
        ("DROP on insert-only", "DROP TABLE shared.notes"),
        ("INSERT on select-only", "INSERT INTO sales.orders VALUES (99, 1)"),
        ("UPDATE on select-only", "UPDATE sales.orders SET amt = 0"),
        ("DELETE on select-only", "DELETE FROM sales.orders"),
        ("ALTER on select-only", "ALTER TABLE sales.orders ADD COLUMN z BIGINT"),
    ]:
        st, _, _, err = http_query(http_port, alice_key, sql)
        check(f"403 42501 for {label}", st == 403 and (err or {}).get("sqlstate") == "42501", (st, err))

    # Per-clause MERGE rights: merge_ins has (select, insert), merge_upd has (select, change)
    st, _, _, err = http_query(http_port, alice_key, "MERGE INTO merge_ins t USING (SELECT 2 AS id, 'm2' AS val) s ON t.id = s.id WHEN NOT MATCHED THEN INSERT VALUES (s.id, s.val)")
    check("MERGE insert-only allowed on merge_ins", st == 200, (st, err))
    st, _, _, err = http_query(http_port, alice_key, "MERGE INTO merge_ins t USING (SELECT 1 AS id, 'x' AS val) s ON t.id = s.id WHEN MATCHED THEN UPDATE SET val = s.val")
    check("MERGE update denied on merge_ins (no change right)", st == 403 and (err or {}).get("sqlstate") == "42501", (st, err))
    st, _, _, err = http_query(http_port, alice_key, "MERGE INTO merge_upd t USING (SELECT 1 AS id, 'u2' AS val) s ON t.id = s.id WHEN MATCHED THEN UPDATE SET val = s.val")
    check("MERGE update allowed on merge_upd", st == 200, (st, err))
    st, _, _, err = http_query(http_port, alice_key, "MERGE INTO merge_upd t USING (SELECT 2 AS id, 'u3' AS val) s ON t.id = s.id WHEN NOT MATCHED THEN INSERT VALUES (s.id, s.val)")
    check("MERGE insert denied on merge_upd (no insert right)", st == 403 and (err or {}).get("sqlstate") == "42501", (st, err))
    st, _, _, err = http_query(http_port, alice_key, "MERGE INTO merge_upd t USING hr.payroll s ON t.id = s.id WHEN MATCHED THEN UPDATE SET val = 'x'")
    check("MERGE with denied source fails with 404", st == 404 and (err or {}).get("sqlstate") == "42P01", (st, err))

    # RENAME to unallowed target name denied
    st, _, _, err = http_query(http_port, alice_key, "ALTER TABLE a RENAME TO forbidden_name")
    check("ALTER TABLE RENAME to unallowed target denied", st == 404 and (err or {}).get("sqlstate") == "42P01", (st, err))

    # 4e. Admin-only operations denied for alice, allowed for boss
    copy_out_path = os.path.join(folder, "dump.parquet")
    admin_only_sqls = [
        ("read_csv", f"SELECT * FROM read_csv('{ext_file}')"),
        ("direct csv path", f"SELECT * FROM '{ext_file}'"),
        ("glob", f"SELECT * FROM glob('{folder}/*.csv')"),
        ("COPY TO path", f"COPY (SELECT * FROM a) TO '{copy_out_path}'"),
        ("CALL procedure", "CALL ancestors_of('a')"),
        ("duckdb_logs()", "SELECT * FROM duckdb_logs()"),
        ("duckdb_secrets()", "SELECT * FROM duckdb_secrets()"),
        ("SET temp_directory", f"SET temp_directory = '{folder}'"),
        ("SET enable_logging", "SET enable_logging = true"),
        ("SET enable_profiling", "SET enable_profiling = 'json'"),
        ("ATTACH :memory:", "ATTACH ':memory:' AS mem"),
    ]
    for label, sql in admin_only_sqls:
        st, _, _, err = http_query(http_port, alice_key, sql)
        check(f"admin-only denied for alice: {label}", st == 403 and (err or {}).get("sqlstate") == "42501", (st, err))
    # Verify admin CAN run read_csv and COPY TO path
    st, _, _, err = http_query(http_port, boss_key, f"SELECT * FROM read_csv('{ext_file}')")
    check("admin boss can read_csv", st == 200, (st, err))
    st, _, _, err = http_query(http_port, boss_key, f"COPY (SELECT * FROM a) TO '{copy_out_path}'")
    check("admin boss can COPY TO path", st == 200 and os.path.exists(copy_out_path), (st, err))

    # HTTP profiling denied for alice, allowed for boss
    st, _, _, err = http_query(http_port, alice_key, "SELECT count(*) FROM a", {"Iceblood-Profile": "1"})
    check("HTTP Iceblood-Profile denied for alice", st == 403 and (err or {}).get("sqlstate") == "42501", (st, err))
    st, rh, _, err = http_query(http_port, boss_key, "SELECT count(*) FROM a", {"Iceblood-Profile": "1"})
    qid = rh.get("Iceblood-Query-Id") or rh.get("iceblood-query-id") or ""
    check("HTTP Iceblood-Profile allowed for boss", st == 200 and len(qid) > 0, (st, rh, err))
    if qid:
        pst, _, _ = http_req(http_port, "GET", f"/v1/query/{qid}/profile", {"Authorization": f"Bearer {alice_key}"})
        check("alice cannot fetch boss's profile", pst in (403, 404), pst)
        pst_b, _, _ = http_req(http_port, "GET", f"/v1/query/{qid}/profile", {"Authorization": f"Bearer {boss_key}"})
        check("boss can fetch own profile", pst_b == 200, pst_b)

    # 5. Listings across HTTP, SQL catalog views, and MCP
    st, alice_main = http_tables(http_port, alice_key)
    st2, alice_hr = http_tables(http_port, alice_key, "hr")
    st3, bob_main = http_tables(http_port, bob_key)
    st4, bob_hr = http_tables(http_port, bob_key, "hr")
    check("GET /v1/tables filters for alice", st == 200 and st2 == 200 and ["a"] in alice_main.get("tables", []) and len(alice_hr.get("tables", [])) == 0, (alice_main, alice_hr))
    check("GET /v1/tables filters for bob", st3 == 200 and st4 == 200 and len(bob_main.get("tables", [])) == 0 and ["hr", "payroll"] in bob_hr.get("tables", []), (bob_main, bob_hr))

    # 6. MCP checks (/mcp: list_tables, describe_table, query, execute, explain)
    _, is_err, txt = mcp_call(http_port, alice_key, "list_tables", {"schema": "hr"})
    check("MCP list_tables(hr) empty for alice", not is_err and "payroll" not in txt, txt)
    _, is_err, txt = mcp_call(http_port, bob_key, "list_tables", {"schema": "hr"})
    check("MCP list_tables(hr) shows payroll for bob", not is_err and "payroll" in txt, txt)
    _, is_err, txt = mcp_call(http_port, bob_key, "list_tables", {})
    check("MCP list_tables() hides main.a from bob", not is_err and '"a"' not in txt, txt)

    _, e1, t1 = mcp_call(http_port, alice_key, "describe_table", {"table": "hr.payroll"})
    _, e2, t2 = mcp_call(http_port, alice_key, "describe_table", {"table": "hr.no_such"})
    check("MCP describe_table indistinguishable for denied vs missing", e1 and e2 and norm_missing(t1, "hr.payroll", "<T>") == norm_missing(t2, "hr.no_such", "<T>"), (t1, t2))

    _, e1, t1 = mcp_call(http_port, alice_key, "query", {"sql": "SELECT * FROM hr.payroll"})
    _, e2, t2 = mcp_call(http_port, alice_key, "query", {"sql": "SELECT * FROM hr.no_such"})
    check("MCP query indistinguishable for denied vs missing", e1 and e2 and norm_missing(t1, "hr.payroll", "<T>") == norm_missing(t2, "hr.no_such", "<T>"), (t1, t2))

    _, e1, t1 = mcp_call(http_port, alice_key, "explain", {"sql": "SELECT * FROM hr.payroll"})
    _, e2, t2 = mcp_call(http_port, alice_key, "explain", {"sql": "SELECT * FROM hr.no_such"})
    check("MCP explain indistinguishable for denied vs missing", e1 and e2 and norm_missing(t1, "hr.payroll", "<T>") == norm_missing(t2, "hr.no_such", "<T>"), (t1, t2))

    _, e1, t1 = mcp_call(http_port, alice_key, "execute", {"sql": "DELETE FROM hr.payroll"})
    _, e2, t2 = mcp_call(http_port, alice_key, "execute", {"sql": "DELETE FROM hr.no_such"})
    check("MCP execute indistinguishable for denied vs missing", e1 and e2 and norm_missing(t1, "hr.payroll", "<T>") == norm_missing(t2, "hr.no_such", "<T>"), (t1, t2))

    # 7. PostgreSQL wire protocol (--pg-listen)
    pg_alice = PgConn(pg_port, "alice", "alice-pass-123")
    pg_bob = PgConn(pg_port, "bob", "bob-pass-123")
    pg_boss = PgConn(pg_port, "boss", "boss-pass-123")
    atexit.register(pg_alice.close)
    atexit.register(pg_bob.close)
    atexit.register(pg_boss.close)

    # Listings over PG wire (SHOW TABLES, SHOW ALL TABLES, information_schema, duckdb_*, pg_catalog)
    for label, sql in [
        ("SHOW ALL TABLES", "SHOW ALL TABLES"),
        ("information_schema.tables", "SELECT table_schema, table_name FROM information_schema.tables"),
        ("information_schema.columns", "SELECT table_schema, table_name, column_name FROM information_schema.columns"),
        ("duckdb_tables()", "SELECT schema_name, table_name FROM duckdb_tables()"),
        ("duckdb_views()", "SELECT schema_name, view_name FROM duckdb_views()"),
        ("duckdb_columns()", "SELECT schema_name, table_name, column_name FROM duckdb_columns()"),
        ("duckdb_indexes()", "SELECT schema_name, table_name, index_name FROM duckdb_indexes()"),
        ("pg_catalog.pg_tables", "SELECT schemaname, tablename FROM pg_catalog.pg_tables"),
        ("pg_catalog.pg_class", "SELECT relname FROM pg_catalog.pg_class"),
    ]:
        arows, aerr = pg_alice.query(sql)
        brows, berr = pg_bob.query(sql)
        a_flat = " ".join(" ".join(str(c) for c in r) for r in arows)
        b_flat = " ".join(" ".join(str(c) for c in r) for r in brows)
        check(f"PG listing {label} hides payroll from alice and a/orders from bob",
              aerr is None and berr is None and "payroll" not in a_flat and "orders" not in b_flat and "v_a" not in b_flat,
              {"alice": (arows, aerr), "bob": (brows, berr)})

    # PG simple query + extended Parse/Describe indistinguishability
    _, e1 = pg_alice.query("SELECT * FROM hr.payroll")
    _, e2 = pg_alice.query("SELECT * FROM hr.no_such")
    check("PG simple query indistinguishable", e1 and e2 and e1["sqlstate"] == e2["sqlstate"] == "42P01" and norm_missing(e1["message"], "hr.payroll", "<T>") == norm_missing(e2["message"], "hr.no_such", "<T>"), (e1, e2))

    _, pe1 = pg_alice.parse_describe("SELECT * FROM hr.payroll WHERE id = $1")
    _, pe2 = pg_alice.parse_describe("SELECT * FROM hr.no_such WHERE id = $1")
    check("PG Parse/Describe indistinguishable (no column type leak)", pe1 and pe2 and pe1["sqlstate"] == pe2["sqlstate"] == "42P01" and norm_missing(pe1["message"], "hr.payroll", "<T>") == norm_missing(pe2["message"], "hr.no_such", "<T>"), (pe1, pe2))

    _, pe_upd = pg_alice.parse_describe("UPDATE hr.payroll SET salary = $1")
    _, pe_miss = pg_alice.parse_describe("UPDATE hr.no_such SET salary = $1")
    check("PG Parse/Describe UPDATE indistinguishable", pe_upd and pe_miss and pe_upd["sqlstate"] == pe_miss["sqlstate"] == "42P01", (pe_upd, pe_miss))

    # PG COPY TO STDOUT
    out_ok, err_ok = pg_bob.copy_to_stdout("COPY (SELECT id FROM hr.payroll ORDER BY id) TO STDOUT")
    out_no, err_no = pg_alice.copy_to_stdout("COPY (SELECT id FROM hr.payroll ORDER BY id) TO STDOUT")
    check("PG COPY TO STDOUT allowed for bob, denied for alice", err_ok is None and "1\n2\n3\n" in out_ok and err_no is not None and err_no["sqlstate"] == "42P01" and out_no == "", (out_ok, err_ok, out_no, err_no))

    # PG session admin-only SET / ATTACH / CREATE SECRET / enable_profiling / enable_logging
    for label, sql, want_codes in [
        ("ATTACH", f"ATTACH '{data_dir}' AS extra", ("42501", "42601")),
        ("ATTACH :memory:", "ATTACH ':memory:' AS mem", ("42501",)),
        ("CREATE SECRET", "CREATE SECRET s1 (TYPE s3, KEY_ID 'a', SECRET 'b')", ("42501", "42601")),
        ("SET temp_directory", f"SET temp_directory = '{folder}'", ("42501",)),
        ("SET enable_logging", "SET enable_logging = true", ("42501",)),
        ("SET enable_profiling", "SET enable_profiling = 'json'", ("42501",)),
        ("PRAGMA enable_profiling", "PRAGMA enable_profiling", ("42501",)),
        ("CALL enable_logging", "CALL enable_logging()", ("42501",)),
    ]:
        _, err = pg_alice.query(sql)
        check(f"PG admin-only denied for alice: {label}", err is not None and err["sqlstate"] in want_codes, err)

    # Verify USE schema does NOT bypass access rules (names compared after full resolution)
    _, err_use = pg_alice.query("USE hr")
    if err_use is None:
        _, e_after_use = pg_alice.query("SELECT * FROM payroll")
        check("PG USE hr + SELECT payroll still denied for alice", e_after_use is not None and e_after_use["sqlstate"] == "42P01", e_after_use)
        pg_alice.query("USE main")

    # 8. Repeated & concurrent allowed-then-denied same-text queries (Twins, JoinCache, Lake.pasts)
    shared_sqls = [
        ("SELECT sum(salary) FROM hr.payroll", bob_key, alice_key, "hr.payroll"),
        ("SELECT p1.id, p2.salary FROM hr.payroll p1 JOIN hr.payroll p2 ON p1.id = p2.id ORDER BY p1.id", bob_key, alice_key, "hr.payroll"),
        ("SELECT sum(id) FROM a", alice_key, bob_key, "a"),
        ("SELECT x.id, y.val FROM a x JOIN a y ON x.id = y.id ORDER BY x.id", alice_key, bob_key, "a"),
    ]
    for sql, ok_tok, no_tok, tname in shared_sqls:
        # Sequential allowed-then-denied
        st_ok, _, _, err_ok = http_query(http_port, ok_tok, sql)
        st_no, _, d_no, err_no = http_query(http_port, no_tok, sql)
        check(f"sequential allowed-then-denied: {sql[:40]}",
              st_ok == 200 and st_no == 404 and (err_no or {}).get("sqlstate") == "42P01",
              (st_ok, err_ok, st_no, err_no))

        # Concurrent storm: 12 workers half allowed, half denied on identical SQL text
        def worker(idx):
            tok = ok_tok if idx % 2 == 0 else no_tok
            st, _, _, err = http_query(http_port, tok, sql)
            return idx % 2 == 0, st, (err or {}).get("sqlstate", "")

        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
            results = list(ex.map(worker, range(24)))
        bad = [r for r in results if (r[0] and r[1] != 200) or (not r[0] and (r[1] != 404 or r[2] != "42P01"))]
        check(f"concurrent allowed/denied isolation: {sql[:40]}", len(bad) == 0, bad[:5])

    # 9. Dynamic SQL (IDENTIFIER and EXECUTE IMMEDIATE) across HTTP, PG simple, PG extended, and Flight
    dyn_denied_on_b = [
        ("FROM IDENTIFIER('b')", "SELECT * FROM IDENTIFIER('b')"),
        ("INSERT IDENTIFIER('b')", "INSERT INTO IDENTIFIER('b') VALUES (9, 'x')"),
        ("UPDATE IDENTIFIER('b')", "UPDATE IDENTIFIER('b') SET val = 'x'"),
        ("DELETE IDENTIFIER('b')", "DELETE FROM IDENTIFIER('b')"),
        ("DROP IDENTIFIER('b')", "DROP TABLE IDENTIFIER('b')"),
        ("EXECUTE IMMEDIATE SELECT b", "EXECUTE IMMEDIATE 'SELECT * FROM b'"),
        ("EXECUTE IMMEDIATE INSERT b", "EXECUTE IMMEDIATE 'INSERT INTO b VALUES (9, ''x'')'"),
        ("EXECUTE IMMEDIATE DROP b", "EXECUTE IMMEDIATE 'DROP TABLE b'"),
        ("EXECUTE IMMEDIATE DESCRIBE b", "EXECUTE IMMEDIATE 'DESCRIBE b'"),
    ]
    for label, sql in dyn_denied_on_b:
        st, _, _, err = http_query(http_port, alice_key, sql)
        check(f"HTTP denied on b for alice: {label}", st == 404 and (err or {}).get("sqlstate") == "42P01", (st, err))
        _, pg_err = pg_alice.query(sql)
        check(f"PG simple denied on b for alice: {label}", pg_err is not None and pg_err["sqlstate"] == "42P01", pg_err)
        _, _, ext_err = pg_alice.exec_extended(sql)
        check(f"PG extended denied on b for alice: {label}", ext_err is not None and ext_err["sqlstate"] == "42P01", ext_err)
        _, fl_err = flight_query(flight_port, alice_key, sql)
        check(f"Flight denied on b for alice: {label}", fl_err is not None, fl_err)

    # Alice CAN use IDENTIFIER('a') and EXECUTE IMMEDIATE on `a` across all protocols.
    st, _, _, err = http_query(http_port, alice_key, "EXECUTE IMMEDIATE 'SELECT count(*) FROM a'")
    check("HTTP EXECUTE IMMEDIATE on a allowed for alice", st == 200, (st, err))
    rows_pg, err_pg = pg_alice.query("EXECUTE IMMEDIATE 'SELECT count(*) FROM a'")
    check("PG simple EXECUTE IMMEDIATE on a returns rows", err_pg is None and len(rows_pg) == 1, (rows_pg, err_pg))
    rows_ext, tag_ext, err_ext = pg_alice.exec_extended("EXECUTE IMMEDIATE 'SELECT count(*) FROM a'")
    check("PG extended EXECUTE IMMEDIATE on a returns rows & SELECT tag", err_ext is None and len(rows_ext) == 1 and tag_ext == "SELECT 1", (rows_ext, tag_ext, err_ext))
    rows_fl, err_fl = flight_query(flight_port, alice_key, "EXECUTE IMMEDIATE 'SELECT count(*) AS c FROM a'")
    check("Flight EXECUTE IMMEDIATE on a allowed for alice", err_fl is None and rows_fl is not None and len(rows_fl["c"]) == 1, (rows_fl, err_fl))

    # Caller without write scope (alice_ro) cannot run EXECUTE IMMEDIATE (even SELECT) or write IDENTIFIER('a').
    pg_ro = PgConn(pg_port, "alice_ro", "alice-ro-pass-123")
    atexit.register(pg_ro.close)
    st, _, _, err = http_query(http_port, alice_ro_key, "SELECT count(*) FROM IDENTIFIER('a')")
    check("HTTP FROM IDENTIFIER('a') allowed without write scope", st == 200, (st, err))
    for label, sql in [
        ("INSERT IDENTIFIER('a')", "INSERT INTO IDENTIFIER('a') VALUES (99, 'no')"),
        ("EXECUTE IMMEDIATE SELECT a", "EXECUTE IMMEDIATE 'SELECT * FROM a'"),
        ("EXECUTE IMMEDIATE INSERT a", "EXECUTE IMMEDIATE 'INSERT INTO a VALUES (99, ''no'')'"),
    ]:
        st, _, _, err = http_query(http_port, alice_ro_key, sql)
        check(f"HTTP denied without write scope: {label}", st == 403 and (err or {}).get("sqlstate") == "42501", (st, err))
        _, pg_err = pg_ro.query(sql)
        check(f"PG simple denied without write scope: {label}", pg_err is not None and pg_err["sqlstate"] == "42501", pg_err)
        _, _, ext_err = pg_ro.exec_extended(sql)
        check(f"PG extended denied without write scope: {label}", ext_err is not None and ext_err["sqlstate"] == "42501", ext_err)
        _, fl_err = flight_query(flight_port, alice_ro_key, sql)
        check(f"Flight denied without write scope: {label}", fl_err is not None, fl_err)

    # Read-only server (no --allow-writes) refuses IDENTIFIER writes, EXECUTE IMMEDIATE, and DO (even no-op) across all protocols.
    ro_http = free_port()
    ro_pg = free_port()
    ro_flight = free_port()
    ro_srv = subprocess.Popen(
        [
            BIN, "serve", "--no-init", "--folder", data_dir, "--auth-config", cfg_path,
            "--listen", f"127.0.0.1:{ro_http}",
            "--pg-listen", f"127.0.0.1:{ro_pg}",
            "--flight-listen", f"127.0.0.1:{ro_flight}",
            "--queries", "2", "--workers", "1",
        ],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    atexit.register(lambda: (ro_srv.terminate(), ro_srv.wait()))
    wait_ready(ro_http, boss_key)
    pg_on_ro = PgConn(ro_pg, "alice", "alice-pass-123")
    atexit.register(pg_on_ro.close)

    st, _, _, err = http_query(ro_http, alice_key, "SELECT count(*) FROM IDENTIFIER('a')")
    check("RO server HTTP FROM IDENTIFIER('a') allowed", st == 200, (st, err))
    for label, sql in [
        ("INSERT IDENTIFIER('a')", "INSERT INTO IDENTIFIER('a') VALUES (99, 'ro')"),
        ("EXECUTE IMMEDIATE SELECT a", "EXECUTE IMMEDIATE 'SELECT * FROM a'"),
        ("EXECUTE IMMEDIATE INSERT a", "EXECUTE IMMEDIATE 'INSERT INTO a VALUES (99, ''ro'')'"),
        ("DO NULL", "DO $$ BEGIN NULL; END $$"),
        ("DO PERFORM a", "DO $$ BEGIN PERFORM * FROM a; END $$"),
    ]:
        st, _, _, err = http_query(ro_http, alice_key, sql)
        check(f"RO server HTTP denied: {label}", st in (400, 403) and (err or {}).get("sqlstate") == "25006", (st, err))
        _, pg_err = pg_on_ro.query(sql)
        check(f"RO server PG simple denied: {label}", pg_err is not None and pg_err["sqlstate"] == "25006", pg_err)
        _, _, ext_err = pg_on_ro.exec_extended(sql)
        check(f"RO server PG extended denied: {label}", ext_err is not None and ext_err["sqlstate"] == "25006", ext_err)
        _, fl_err = flight_query(ro_flight, alice_key, sql)
        check(f"RO server Flight denied: {label}", fl_err is not None, fl_err)

    # 9b. DO blocks across HTTP, PG simple, PG extended, Flight, and MCP (allowed, hidden table b, and write scope)
    do_denied_on_b = [
        ("DO IF b", "DO $$ BEGIN IF (SELECT count(*) FROM b) > 0 THEN NULL; END IF; END $$"),
        ("DO FOR b", "DO $$ BEGIN FOR r IN SELECT id FROM b LOOP NULL; END LOOP; END $$"),
        ("DO PERFORM b", "DO $$ BEGIN PERFORM * FROM b; END $$"),
        ("DO SELECT INTO b", "DO $$ DECLARE x BIGINT; BEGIN SELECT id INTO x FROM b; END $$"),
        ("DO EXECUTE b", "DO $$ BEGIN EXECUTE 'SELECT * FROM b'; END $$"),
        ("DO INSERT b", "DO $$ BEGIN INSERT INTO b VALUES (9, 'x'); END $$"),
    ]
    for label, sql in do_denied_on_b:
        st, _, _, err = http_query(http_port, alice_key, sql)
        check(f"HTTP DO denied on b for alice: {label}", st == 404 and (err or {}).get("sqlstate") == "42P01", (st, err))
        _, pg_err = pg_alice.query(sql)
        check(f"PG simple DO denied on b for alice: {label}", pg_err is not None and pg_err["sqlstate"] == "42P01", pg_err)
        _, _, ext_err = pg_alice.exec_extended(sql)
        check(f"PG extended DO denied on b for alice: {label}", ext_err is not None and ext_err["sqlstate"] == "42P01", ext_err)
        _, fl_err = flight_query(flight_port, alice_key, sql)
        check(f"Flight DO denied on b for alice: {label}", fl_err is not None, fl_err)

    # Alice CAN run DO on `a` across HTTP, PG simple, PG extended, Flight, and MCP execute tool.
    do_ok_sql = "DO $$ BEGIN IF (SELECT count(*) FROM a) >= 0 THEN RAISE NOTICE 'ok_a'; END IF; END $$"
    st, _, _, err = http_query(http_port, alice_key, do_ok_sql)
    check("HTTP DO on a allowed for alice", st == 200, (st, err))
    _, err_pg = pg_alice.query(do_ok_sql)
    check("PG simple DO on a allowed for alice", err_pg is None, err_pg)
    _, tag_do, err_ext = pg_alice.exec_extended(do_ok_sql)
    check("PG extended DO on a returns DO tag", err_ext is None and tag_do == "DO", (tag_do, err_ext))
    _, err_fl = flight_query(flight_port, alice_key, do_ok_sql)
    check("Flight DO on a allowed for alice", err_fl is None, err_fl)

    # PG Parse/Describe on DO must NOT execute the block.
    _, p_do_err = pg_alice.parse_describe("DO $$ BEGIN INSERT INTO a VALUES (8888, 'no_run'); END $$")
    check("PG Parse/Describe DO succeeds without executing", p_do_err is None, p_do_err)
    r_chk, e_chk = pg_alice.query("SELECT count(*) FROM a WHERE id = 8888")
    check("PG Parse/Describe DO did not insert", e_chk is None and r_chk == [["0"]], (r_chk, e_chk))

    # MCP: `query` tool refuses DO; `execute` tool runs DO on `a`, hides `hr.payroll`, and is denied without query:mutate.
    _, is_err_q, txt_q = mcp_call(http_port, alice_key, "query", {"sql": do_ok_sql})
    check("MCP query tool refuses DO", is_err_q is True, txt_q)
    _, is_err_e, txt_e = mcp_call(http_port, alice_key, "execute", {"sql": do_ok_sql})
    check("MCP execute tool runs DO on a", is_err_e is False, txt_e)
    _, is_err_b1, txt_b1 = mcp_call(http_port, alice_key, "execute", {"sql": "DO $$ BEGIN PERFORM * FROM hr.payroll; END $$"})
    _, is_err_b2, txt_b2 = mcp_call(http_port, alice_key, "execute", {"sql": "DO $$ BEGIN PERFORM * FROM hr.no_such; END $$"})
    check("MCP execute tool hides hr.payroll inside DO", is_err_b1 and is_err_b2 and norm_missing(txt_b1, "hr.payroll", "<T>") == norm_missing(txt_b2, "hr.no_such", "<T>"), (txt_b1, txt_b2))
    st_ro_m, is_err_ro, txt_ro_m = mcp_call(http_port, alice_ro_key, "execute", {"sql": do_ok_sql})
    check("MCP execute tool denied without query:mutate", st_ro_m == 403 or is_err_ro is True, (st_ro_m, is_err_ro, txt_ro_m))

    # Caller without write scope (alice_ro) cannot run DO across any protocol (and learns nothing about b).
    for label, sql in [
        ("DO NULL", "DO $$ BEGIN NULL; END $$"),
        ("DO PERFORM b", "DO $$ BEGIN PERFORM * FROM b; END $$"),
    ]:
        st, _, _, err = http_query(http_port, alice_ro_key, sql)
        check(f"HTTP DO denied without write scope: {label}", st == 403 and (err or {}).get("sqlstate") == "42501", (st, err))
        _, pg_err = pg_ro.query(sql)
        check(f"PG simple DO denied without write scope: {label}", pg_err is not None and pg_err["sqlstate"] == "42501", pg_err)
        _, _, ext_err = pg_ro.exec_extended(sql)
        check(f"PG extended DO denied without write scope: {label}", ext_err is not None and ext_err["sqlstate"] == "42501", ext_err)
        _, fl_err = flight_query(flight_port, alice_ro_key, sql)
        check(f"Flight DO denied without write scope: {label}", fl_err is not None, fl_err)

    # Read-only server (no --allow-writes) also refuses DO for admin boss, on hidden table b, and over MCP.
    for label, sql in [
        ("DO NULL", "DO $$ BEGIN NULL; END $$"),
        ("DO PERFORM b", "DO $$ BEGIN PERFORM * FROM b; END $$"),
    ]:
        st_b, _, _, err_b = http_query(ro_http, boss_key, sql)
        check(f"RO server HTTP DO refused for boss ({label})", st_b == 403 and (err_b or {}).get("sqlstate") == "25006", (st_b, err_b))
        st_m, is_err_m, txt_m = mcp_call(ro_http, alice_key, "execute", {"sql": sql})
        check(f"RO server MCP execute DO refused ({label})", st_m == 403 or is_err_m, (st_m, is_err_m, txt_m))

    # 10. Materialized view access & caller-dependence checks
    # 10a. REFRESH by caller with select+change on mv_secret but no right on hr.payroll must NOT name hr.payroll.
    st_ms, _, d_ms, e_ms = http_query(http_port, alice_key, "SELECT * FROM mv_secret")
    st_mr, _, d_mr, e_mr = http_query(http_port, alice_key, "REFRESH MATERIALIZED VIEW mv_secret")
    msg_ms = (e_ms or {}).get("message", "") or d_ms.decode(errors="replace")
    msg_mr = (e_mr or {}).get("message", "") or d_mr.decode(errors="replace")
    check("HTTP SELECT mv_secret hides source", st_ms == 403 and "view mv_secret needs a right that the caller doesn't have" in msg_ms and "payroll" not in msg_ms, (st_ms, msg_ms))
    check("HTTP REFRESH mv_secret gives same masked error as SELECT", st_mr == 403 and "view mv_secret needs a right that the caller doesn't have" in msg_mr and "payroll" not in msg_mr, (st_mr, msg_mr))

    # 10b. Caller-dependent MV is refused even with GRACE PERIOD (current_user, iceblood_principal_*, has_table_privilege).
    for label, expr in [
        ("current_user", "owner = current_user"),
        ("session_user", "owner = session_user"),
        ("iceblood_principal_subject", "owner = iceblood_principal_subject()"),
        ("has_table_privilege", "has_table_privilege('u', 'mv_owners', 'select')"),
    ]:
        st_cd, _, _, e_cd = http_query(
            http_port, alice_key,
            f"CREATE MATERIALIZED VIEW mv_caller_bad GRACE PERIOD INTERVAL '1 day' AS SELECT owner, secret FROM mv_owners WHERE {expr}",
        )
        check(f"CREATE MV with GRACE PERIOD refuses {label}", st_cd in (400, 403), (st_cd, e_cd))

    # 10c. Nested plain view replaced later to use current_user: GRACE PERIOD must NOT serve alice's rows to carol, and REFRESH fails.
    st_rep, _, _, e_rep = http_query(
        http_port, boss_key,
        "CREATE OR REPLACE VIEW v_mv_owner AS SELECT owner, secret FROM mv_owners WHERE owner = current_user",
    )
    check("boss replaces v_mv_owner with current_user filter", st_rep == 200, (st_rep, e_rep))
    st_al, _, d_al, e_al = http_query(http_port, alice_key, "SELECT owner, secret FROM mv_owner_grace")
    st_ca, _, d_ca, e_ca = http_query(http_port, carol_key, "SELECT owner, secret FROM mv_owner_grace")
    al_rows = pa.ipc.open_stream(d_al).read_all().to_pydict() if st_al == 200 else {}
    ca_rows = pa.ipc.open_stream(d_ca).read_all().to_pydict() if st_ca == 200 else {}
    check("alice sees only alice rows on mv_owner_grace", st_al == 200 and al_rows == {"owner": ["alice"], "secret": [101]}, (st_al, al_rows, e_al))
    check("carol sees only carol rows on mv_owner_grace (never alice cached rows)", st_ca == 200 and ca_rows == {"owner": ["carol"], "secret": [202]}, (st_ca, ca_rows, e_ca))
    st_rf, _, _, e_rf = http_query(http_port, boss_key, "REFRESH MATERIALIZED VIEW mv_owner_grace")
    check("REFRESH of caller-dependent mv_owner_grace fails", st_rf in (400, 403), (st_rf, e_rf))

    # 11. Confirm hr.payroll and b are completely unchanged after all denied write attempts
    rows_after, err_after = pg_boss.query("SELECT id, salary FROM hr.payroll ORDER BY id")
    check("hr.payroll completely unchanged after denied writes",
          err_after is None and rows_after == [["1", "90000"], ["2", "120000"], ["3", "150000"]],
          (rows_after, err_after))
    rows_b, err_b = pg_boss.query("SELECT id, val FROM b ORDER BY id")
    check("b completely unchanged after denied dynamic writes",
          err_b is None and rows_b == [["1", "b1"]],
          (rows_b, err_b))

    print(f"access: {'all passed' if failed == 0 else f'{failed} failed'}", flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    run()
