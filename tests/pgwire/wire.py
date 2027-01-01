"""Shared PostgreSQL v3.0 / v3.2 wire-protocol client, codec helpers, and server harness."""
import base64
import decimal
import hashlib
import hmac
import os
import socket
import ssl
import struct
import subprocess
import tempfile
import time


# Well-known PostgreSQL OIDs
OID_BOOL = 16
OID_BYTEA = 17
OID_CHAR = 18
OID_NAME = 19
OID_INT8 = 20
OID_INT2 = 21
OID_INT4 = 23
OID_TEXT = 25
OID_OID = 26
OID_JSON = 114
OID_FLOAT4 = 700
OID_FLOAT8 = 701
OID_VARCHAR = 1043
OID_DATE = 1082
OID_TIME = 1083
OID_TIMESTAMP = 1114
OID_TIMESTAMPTZ = 1184
OID_INTERVAL = 1186
OID_TIMETZ = 1266
OID_NUMERIC = 1700
OID_UUID = 2950
OID_JSONB = 3802
OID_BOOL_ARRAY = 1000
OID_INT2_ARRAY = 1005
OID_INT4_ARRAY = 1007
OID_TEXT_ARRAY = 1009
OID_INT8_ARRAY = 1016
OID_FLOAT4_ARRAY = 1021
OID_FLOAT8_ARRAY = 1022
OID_NUMERIC_ARRAY = 1231
OID_UUID_ARRAY = 2951


def pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def generate_test_cert(directory: str) -> tuple[str, str, bytes]:
    """Generate a non-CA ECDSA P-256 leaf cert + key and return (cert_path, key_path, sha256_der)."""
    cert_path = os.path.join(directory, "server.crt")
    key_path = os.path.join(directory, "server.key")
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "ec",
            "-pkeyopt", "ec_paramgen_curve:prime256v1",
            "-keyout", key_path, "-out", cert_path,
            "-days", "1", "-nodes", "-subj", "/CN=localhost",
            "-addext", "basicConstraints=CA:FALSE",
            "-addext", "keyUsage=digitalSignature",
            "-addext", "extendedKeyUsage=serverAuth",
            "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )
    der_bytes = subprocess.run(
        ["openssl", "x509", "-in", cert_path, "-outform", "DER"],
        check=True,
        capture_output=True,
    ).stdout
    return cert_path, key_path, hashlib.sha256(der_bytes).digest()


def make_msg(tag: bytes, payload: bytes) -> bytes:
    return tag + struct.pack("!I", 4 + len(payload)) + payload


def make_startup(major: int, minor: int, params: list[tuple[str, str]]) -> bytes:
    body = struct.pack("!HH", major, minor)
    for k, v in params:
        body += k.encode() + b"\x00" + v.encode() + b"\x00"
    body += b"\x00"
    return struct.pack("!I", 4 + len(body)) + body


def make_ssl_request() -> bytes:
    return struct.pack("!II", 8, 80877103)


def make_gss_request() -> bytes:
    return struct.pack("!II", 8, 80877104)


def make_cancel_request(pid: int, secret: bytes) -> bytes:
    return struct.pack("!IIi", 12 + len(secret), 80877102, pid) + secret


def make_parse(name: str, sql: str, param_oids: list[int] | None = None) -> bytes:
    oids = param_oids or []
    payload = name.encode() + b"\x00" + sql.encode() + b"\x00" + struct.pack("!H", len(oids))
    for oid in oids:
        payload += struct.pack("!I", oid)
    return make_msg(b"P", payload)


def make_bind(
    portal: str,
    stmt: str,
    param_formats: list[int] | None = None,
    params: list[bytes | None] | None = None,
    result_formats: list[int] | None = None,
) -> bytes:
    pf = param_formats or []
    ps = params or []
    rf = result_formats or []
    out = bytearray()
    out += portal.encode() + b"\x00" + stmt.encode() + b"\x00"
    out += struct.pack("!H", len(pf))
    for c in pf:
        out += struct.pack("!h", c)
    out += struct.pack("!H", len(ps))
    for p in ps:
        if p is None:
            out += struct.pack("!i", -1)
        else:
            out += struct.pack("!i", len(p)) + p
    out += struct.pack("!H", len(rf))
    for c in rf:
        out += struct.pack("!h", c)
    return make_msg(b"B", bytes(out))


def make_describe(target: bytes, name: str) -> bytes:
    assert target in (b"S", b"P")
    return make_msg(b"D", target + name.encode() + b"\x00")


def make_execute(portal: str, max_rows: int = 0) -> bytes:
    return make_msg(b"E", portal.encode() + b"\x00" + struct.pack("!i", max_rows))


def make_close(target: bytes, name: str) -> bytes:
    assert target in (b"S", b"P")
    return make_msg(b"C", target + name.encode() + b"\x00")


def make_query(sql: str) -> bytes:
    return make_msg(b"Q", sql.encode() + b"\x00")


def make_flush() -> bytes:
    return make_msg(b"H", b"")


def make_sync() -> bytes:
    return make_msg(b"S", b"")


def make_terminate() -> bytes:
    return make_msg(b"X", b"")


def make_copy_data(data: bytes) -> bytes:
    return make_msg(b"d", data)


def make_copy_done() -> bytes:
    return make_msg(b"c", b"")


def make_copy_fail(msg: str) -> bytes:
    return make_msg(b"f", msg.encode() + b"\x00")


def parse_error_fields(body: bytes) -> dict[str, str]:
    out = {}
    i = 0
    while i < len(body) and body[i] != 0:
        code = chr(body[i])
        end = body.index(0, i + 1)
        out[code] = body[i + 1 : end].decode("utf-8", "replace")
        i = end + 1
    return out


def parse_row_description(body: bytes) -> list[dict]:
    ncols = struct.unpack("!H", body[:2])[0]
    at = 2
    fields = []
    for _ in range(ncols):
        end = body.index(0, at)
        name = body[at:end].decode("utf-8")
        at = end + 1
        table_oid, col_id, type_oid, type_size, type_mod, fmt = struct.unpack("!IhIhih", body[at : at + 18])
        at += 18
        fields.append({
            "name": name,
            "table_oid": table_oid,
            "column_id": col_id,
            "type_oid": type_oid,
            "type_size": type_size,
            "type_mod": type_mod,
            "format_code": fmt,
        })
    return fields


def parse_param_description(body: bytes) -> list[int]:
    n = struct.unpack("!H", body[:2])[0]
    return [struct.unpack("!I", body[2 + 4 * i : 6 + 4 * i])[0] for i in range(n)]


def parse_data_row(body: bytes) -> list[bytes | None]:
    ncols = struct.unpack("!H", body[:2])[0]
    at = 2
    vals = []
    for _ in range(ncols):
        flen = struct.unpack("!i", body[at : at + 4])[0]
        at += 4
        if flen == -1:
            vals.append(None)
        else:
            vals.append(body[at : at + flen])
            at += flen
    return vals


def parse_copy_response(body: bytes) -> tuple[int, list[int]]:
    overall = body[0]
    ncols = struct.unpack("!H", body[1:3])[0]
    fmts = [struct.unpack("!h", body[3 + 2 * i : 5 + 2 * i])[0] for i in range(ncols)]
    return overall, fmts


def parse_parameter_status(body: bytes) -> tuple[str, str]:
    z1 = body.index(0)
    z2 = body.index(0, z1 + 1)
    return body[:z1].decode("utf-8"), body[z1 + 1 : z2].decode("utf-8")


def parse_backend_key_data(body: bytes) -> tuple[int, bytes]:
    pid = struct.unpack("!i", body[:4])[0]
    return pid, body[4:]


def parse_command_tag(body: bytes) -> str:
    return body[:-1].decode("utf-8") if body.endswith(b"\x00") else body.decode("utf-8")


def decode_pg_numeric_bin(raw: bytes) -> decimal.Decimal:
    """Decode PostgreSQL binary NUMERIC format into Python Decimal."""
    ndigits, weight, sign, dscale = struct.unpack("!HhHH", raw[:8])
    if sign == 0xC000:
        return decimal.Decimal("NaN")
    if sign == 0xD000:
        return decimal.Decimal("Infinity")
    if sign == 0xF000:
        return decimal.Decimal("-Infinity")
    assert sign in (0x0000, 0x4000), f"unknown PG numeric sign 0x{sign:04x}"
    digits = [struct.unpack("!H", raw[8 + 2 * i : 10 + 2 * i])[0] for i in range(ndigits)]
    with decimal.localcontext() as ctx:
        ctx.prec = 60
        if ndigits == 0:
            val = decimal.Decimal(0)
        else:
            total = decimal.Decimal(0)
            for i, d in enumerate(digits):
                total += decimal.Decimal(d) * (decimal.Decimal(10000) ** (weight - i))
            val = -total if sign == 0x4000 else total
        if dscale > 0:
            val = val.quantize(decimal.Decimal(10) ** (-dscale))
        return val


def decode_pg_array_bin(raw: bytes) -> tuple[int, int, int, list[tuple[int, int]], list[bytes | None]]:
    """Decode PostgreSQL binary array header and element raw bytes."""
    ndim, has_null, elem_oid = struct.unpack("!iii", raw[:12])
    at = 12
    dims = []
    total = 1 if ndim > 0 else 0
    for _ in range(ndim):
        dim_len, lbound = struct.unpack("!ii", raw[at : at + 8])
        at += 8
        dims.append((dim_len, lbound))
        total *= dim_len
    items = []
    for _ in range(total):
        elen = struct.unpack("!i", raw[at : at + 4])[0]
        at += 4
        if elen == -1:
            items.append(None)
        else:
            items.append(raw[at : at + elen])
            at += elen
    assert at == len(raw), f"trailing bytes in binary array: {at} != {len(raw)}"
    return ndim, has_null, elem_oid, dims, items


class PgConn:
    """Raw PostgreSQL wire-protocol client with full control over framing, TLS, and fragmentation."""

    def __init__(self, host: str, port: int, timeout: float = 10.0):
        self.host = host
        self.port = port
        self.sock: socket.socket | ssl.SSLSocket = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.pid: int = 0
        self.secret: bytes = b""
        self.params: dict[str, str] = {}

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def settimeout(self, t: float):
        self.sock.settimeout(t)

    def sendall(self, data: bytes):
        self.sock.sendall(data)

    def send_fragmented(self, data: bytes, chunk: int = 1, delay: float = 0.0):
        for i in range(0, len(data), chunk):
            self.sock.sendall(data[i : i + chunk])
            if delay > 0:
                time.sleep(delay)

    def recv_exact(self, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise EOFError(f"unexpected EOF after {len(buf)}/{n} bytes")
            buf.extend(chunk)
        return bytes(buf)

    def read_msg(self) -> tuple[bytes, bytes]:
        hdr = self.recv_exact(5)
        tag = hdr[:1]
        length = struct.unpack("!I", hdr[1:5])[0]
        assert length >= 4, f"invalid frame length {length} for tag {tag!r}"
        body = self.recv_exact(length - 4)
        return tag, body

    def read_until_rfq(self) -> list[tuple[bytes, bytes]]:
        msgs = []
        while True:
            tag, body = self.read_msg()
            msgs.append((tag, body))
            if tag == b"S":
                k, v = parse_parameter_status(body)
                self.params[k] = v
            elif tag == b"K":
                self.pid, self.secret = parse_backend_key_data(body)
            elif tag == b"Z":
                return msgs

    def upgrade_starttls(self, alpn: list[str] | None = None):
        self.sendall(make_ssl_request())
        resp = self.recv_exact(1)
        assert resp == b"S", f"expected 'S' for SSLRequest, got {resp!r}"
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        if alpn:
            ctx.set_alpn_protocols(alpn)
        self.sock = ctx.wrap_socket(self.sock, server_hostname="localhost")

    def upgrade_direct_tls(self, alpn: list[str] | None = None):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        if alpn:
            ctx.set_alpn_protocols(alpn)
        self.sock = ctx.wrap_socket(self.sock, server_hostname="localhost")

    def startup_and_auth(
        self,
        user: str = "postgres",
        database: str = "iceblood",
        password: str | None = None,
        cert_hash: bytes | None = None,
        major: int = 3,
        minor: int = 0,
        extra_params: list[tuple[str, str]] | None = None,
        force_mech: str | None = None,
    ) -> list[tuple[bytes, bytes]]:
        params = [("user", user), ("database", database)]
        if extra_params:
            params.extend(extra_params)
        self.sendall(make_startup(major, minor, params))
        prefix: list[tuple[bytes, bytes]] = []
        while True:
            tag, body = self.read_msg()
            prefix.append((tag, body))
            if tag == b"v":
                continue
            if tag == b"E":
                return prefix
            assert tag == b"R", f"expected auth message 'R', got {tag!r} {body!r}"
            auth_type = struct.unpack("!I", body[:4])[0]
            if auth_type == 0:
                rest = self.read_until_rfq()
                return prefix + rest
            if auth_type == 10:
                assert password is not None, "server requested SCRAM auth but no password provided"
                mechs = [m.decode() for m in body[4:].split(b"\x00") if m]
                if force_mech is not None:
                    mech = force_mech
                    use_plus = mech == "SCRAM-SHA-256-PLUS"
                else:
                    use_plus = cert_hash is not None and "SCRAM-SHA-256-PLUS" in mechs
                    mech = "SCRAM-SHA-256-PLUS" if use_plus else "SCRAM-SHA-256"
                    assert mech in mechs, f"{mech} not in {mechs}"
                client_nonce = base64.b64encode(os.urandom(18)).decode()
                gs2 = b"p=tls-server-end-point,," if use_plus else b"n,,"
                client_first_bare = f"n={user},r={client_nonce}".encode()
                client_first = gs2 + client_first_bare
                init_payload = mech.encode() + b"\x00" + struct.pack("!I", len(client_first)) + client_first
                self.sendall(make_msg(b"p", init_payload))

                t2, b2 = self.read_msg()
                prefix.append((t2, b2))
                if t2 == b"E":
                    return prefix
                assert t2 == b"R" and struct.unpack("!I", b2[:4])[0] == 11, f"expected SASLContinue, got {t2!r} {b2!r}"
                server_first = b2[4:].decode()
                sf = dict(part.split("=", 1) for part in server_first.split(","))
                full_nonce = sf["r"]
                salt = base64.b64decode(sf["s"])
                iters = int(sf["i"])
                salted_pw = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iters)
                client_key = hmac.new(salted_pw, b"Client Key", hashlib.sha256).digest()
                stored_key = hashlib.sha256(client_key).digest()
                server_key = hmac.new(salted_pw, b"Server Key", hashlib.sha256).digest()
                cbind_input = gs2 + (cert_hash if use_plus and cert_hash is not None else b"")
                c_attr = base64.b64encode(cbind_input).decode()
                cf_wo_proof = f"c={c_attr},r={full_nonce}".encode()
                auth_msg = client_first_bare + b"," + server_first.encode() + b"," + cf_wo_proof
                client_sig = hmac.new(stored_key, auth_msg, hashlib.sha256).digest()
                proof = bytes(a ^ b for a, b in zip(client_key, client_sig))
                expected_srv_sig = hmac.new(server_key, auth_msg, hashlib.sha256).digest()
                self.sendall(make_msg(b"p", cf_wo_proof + b",p=" + base64.b64encode(proof)))

                t3, b3 = self.read_msg()
                prefix.append((t3, b3))
                if t3 == b"E":
                    return prefix
                assert t3 == b"R" and struct.unpack("!I", b3[:4])[0] == 12, f"expected SASLFinal, got {t3!r} {b3!r}"
                assert b3[4:].decode() == "v=" + base64.b64encode(expected_srv_sig).decode()
                rest = self.read_until_rfq()
                assert rest[0] == (b"R", struct.pack("!I", 0)), f"expected AuthOk, got {rest[0]}"
                return prefix + rest
            raise AssertionError(f"unsupported auth type {auth_type}")

    def query(self, sql: str) -> list[tuple[bytes, bytes]]:
        self.sendall(make_query(sql))
        return self.read_until_rfq()


class PgServer:
    """Context manager launching a live multi-process `iceblood serve --pg-listen` instance."""

    def __init__(
        self,
        binary: str,
        token: str | None = None,
        tls: bool = True,
        allow_writes: bool = True,
        queries: int = 4,
        extra_args: list[str] | None = None,
    ):
        self.binary = binary
        self.token = token
        self.tls = tls
        self.allow_writes = allow_writes
        self.queries = queries
        self.extra_args = extra_args or []
        self.tmpdir_obj = None
        self.tmpdir = ""
        self.data_dir = ""
        self.cert_path = ""
        self.key_path = ""
        self.cert_hash: bytes | None = None
        self.http_port = 0
        self.pg_port = 0
        self.proc: subprocess.Popen | None = None

    def __enter__(self) -> "PgServer":
        self.tmpdir_obj = tempfile.TemporaryDirectory(prefix="iceblood-pgtest-")
        self.tmpdir = self.tmpdir_obj.name
        self.data_dir = os.path.join(self.tmpdir, "data")
        os.makedirs(self.data_dir)
        self.http_port = pick_free_port()
        self.pg_port = pick_free_port()

        cmd = [
            self.binary, "serve",
            "--listen", f"127.0.0.1:{self.http_port}",
            "--pg-listen", f"127.0.0.1:{self.pg_port}",
            "--folder", self.data_dir,
            "--no-init",
            "--queries", str(self.queries),
        ]
        if self.allow_writes:
            cmd.append("--allow-writes")
        if self.tls:
            self.cert_path, self.key_path, self.cert_hash = generate_test_cert(self.tmpdir)
            cmd.extend(["--cert", self.cert_path, "--key", self.key_path])
        cmd.extend(self.extra_args)

        env = os.environ.copy()
        if self.token is not None:
            env["ICEBLOOD_TOKEN"] = self.token
        else:
            env.pop("ICEBLOOD_TOKEN", None)

        # A file rather than a pipe, which nobody would read: an engine that crashes writes its backtrace there, and would wait for room.
        self.errors = tempfile.TemporaryFile("w+")
        self.proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=self.errors, text=True)
        deadline = time.time() + 15.0
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.pg_port), timeout=0.3):
                    return self
            except OSError:
                if self.proc.poll() is not None:
                    raise RuntimeError(f"iceblood exited early (rc={self.proc.returncode}):\n{self.said()}")
                time.sleep(0.05)
        raise RuntimeError("timed out waiting for --pg-listen port")

    def said(self) -> str:
        """What the server and its engines have written to standard error."""
        self.errors.seek(0)
        return self.errors.read()

    def connect(self, use_tls: bool | None = None, direct_tls: bool = False, alpn: list[str] | None = None, **auth_kw) -> PgConn:
        if use_tls is None:
            use_tls = self.tls
        c = PgConn("127.0.0.1", self.pg_port)
        if use_tls:
            if direct_tls:
                c.upgrade_direct_tls(alpn=alpn if alpn is not None else ["postgresql"])
            else:
                c.upgrade_starttls(alpn=alpn)
        msgs = c.startup_and_auth(
            password=self.token,
            cert_hash=self.cert_hash if use_tls else None,
            **auth_kw,
        )
        assert msgs[-1][0] == b"Z", f"startup failed: {msgs}"
        return c

    def __exit__(self, *args):
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        if self.tmpdir_obj is not None:
            self.tmpdir_obj.cleanup()
