"""`iceblood serve --auth-config`, `iceblood login` and `iceblood auth`, with an identity provider of the script's own.

Usage: python3 tests/server/auth.py /path/to/iceblood
Needs openssl.
"""
import atexit, base64, hashlib, http.client, http.server, json, os, re, socket, subprocess, sys, tempfile, threading, time
import urllib.parse

BIN = os.path.abspath(sys.argv[1])
failed = 0


def check(what, ok, got=""):
    global failed
    if not ok:
        failed += 1
    print(("ok    " if ok else "WRONG ") + what + ("" if ok else f": {str(got)[:600]}"), flush=True)


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def openssl(*args, given=b""):
    return subprocess.run(["openssl", *args], input=given, capture_output=True, check=True).stdout


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class RsaKey:
    def __init__(self, folder, kid):
        self.kid = kid
        self.path = os.path.join(folder, kid + ".pem")
        openssl("genrsa", "-out", self.path, "2048")
        self.n = bytes.fromhex(openssl("rsa", "-in", self.path, "-noout", "-modulus").decode().split("=")[1].strip())

    def public(self):
        return {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": self.kid, "n": b64u(self.n), "e": "AQAB"}

    def sign(self, claims, typ="JWT"):
        head = b64u(json.dumps({"alg": "RS256", "typ": typ, "kid": self.kid}).encode())
        pay = b64u(json.dumps(claims).encode())
        msg = f"{head}.{pay}"
        sig = openssl("dgst", "-sha256", "-sign", self.path, given=msg.encode())
        return f"{msg}.{b64u(sig)}"


def make_p256_jwk(folder, kid):
    pem = os.path.join(folder, kid + "_ec.pem")
    openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", pem)
    txt = openssl("ec", "-in", pem, "-text", "-noout").decode()
    priv_m = re.search(r"priv:\s*([0-9a-fA-F:\s]+?)pub:", txt, re.S)
    pub_m = re.search(r"pub:\s*([0-9a-fA-F:\s]+?)ASN1", txt, re.S)
    priv_b = bytes.fromhex(re.sub(r"[^0-9a-fA-F]", "", priv_m.group(1)))
    pub_b = bytes.fromhex(re.sub(r"[^0-9a-fA-F]", "", pub_m.group(1)))
    assert len(pub_b) == 65 and pub_b[0] == 4
    priv_b = priv_b.rjust(32, b"\x00")[-32:]
    x, y = pub_b[1:33], pub_b[33:65]
    return {"kty": "EC", "crv": "P-256", "alg": "ES256", "kid": kid, "x": b64u(x), "y": b64u(y), "d": b64u(priv_b)}


class MockIdp(http.server.ThreadingHTTPServer):
    def __init__(self, port):
        self.issuer = f"http://127.0.0.1:{port}"
        self.keys = []
        self.codes = {}
        super().__init__(("127.0.0.1", port), MockIdp.Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            p = self.server
            if self.path == "/.well-known/openid-configuration":
                body = {
                    "issuer": p.issuer,
                    "jwks_uri": f"{p.issuer}/keys",
                    "authorization_endpoint": f"{p.issuer}/authorize",
                    "token_endpoint": f"{p.issuer}/token",
                }
                self._send_json(200, body)
            elif self.path == "/keys":
                self._send_json(200, {"keys": [k.public() for k in p.keys]})
            else:
                self._send_json(404, {"error": "not_found"})

        def do_POST(self):
            p = self.server
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode()
            if self.path == "/token":
                form = dict(urllib.parse.parse_qsl(raw))
                entry = p.codes.pop(form.get("code", ""), None)
                if not entry:
                    self._send_json(400, {"error": "invalid_grant"})
                    return
                expected_ch = b64u(hashlib.sha256(form.get("code_verifier", "").encode()).digest())
                if expected_ch != entry["challenge"]:
                    self._send_json(400, {"error": "invalid_grant", "detail": "pkce"})
                    return
                self._send_json(200, {"id_token": entry["id_token"], "token_type": "Bearer"})
            else:
                self._send_json(404, {"error": "not_found"})

        def _send_json(self, status, obj):
            out = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass


def req(port, method, path, headers=None, body=b""):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    conn.request(method, path, body=body, headers=headers or {})
    resp = conn.getresponse()
    data = resp.read()
    hdrs = dict(resp.getheaders())
    conn.close()
    return resp.status, hdrs, data


def run():
    tmp = tempfile.TemporaryDirectory()
    atexit.register(tmp.cleanup)
    folder = tmp.name

    # 1. CLI subcommands: iceblood auth gen-key & hash-password
    gen_out = subprocess.run([BIN, "auth", "gen-key", "--kid", "cap-1"], capture_output=True, text=True, check=True)
    gen_json = json.loads(gen_out.stdout)
    check("cli auth gen-key emits ES256 signing_jwk and verify_jwks",
          gen_json.get("signing_jwk", {}).get("crv") == "P-256" and len(gen_json.get("verify_jwks", {}).get("keys", [])) == 1,
          gen_out.stdout)

    hp_out = subprocess.run([BIN, "auth", "hash-password"], input="s3cret!pass\n", capture_output=True, text=True, check=True)
    hp_json = json.loads(hp_out.stdout)
    check("cli auth hash-password emits SCRAM verifier",
          len(hp_json.get("stored_key", "")) == 64 and len(hp_json.get("server_key", "")) == 64 and hp_json.get("iterations", 0) >= 4096,
          hp_out.stdout)

    # 2. Seed local tables inside --folder using `iceblood` CLI for several engine processes to read.
    data_dir = os.path.join(folder, "warehouse")
    os.makedirs(data_dir)
    seed_sql = (
        "CREATE TABLE customers (id BIGINT, tenant TEXT, email TEXT); "
        "INSERT INTO customers VALUES "
        "(1, 'acme', 'alice@acme.com'), "
        "(2, 'acme', 'ops@acme.com'), "
        "(3, 'beta', 'bob@beta.io'); "
        "CREATE TABLE secrets (id BIGINT, note TEXT); "
        "INSERT INTO secrets VALUES (1, 'top-secret');"
    )
    subprocess.run([BIN, "--no-init", "--folder", data_dir, seed_sql], capture_output=True, text=True, check=True)

    # 3. Start mock OIDC IdP + prepare auth.json config
    idp_port = free_port()
    idp = MockIdp(idp_port)
    k1 = RsaKey(folder, "idp-k1")
    k2 = RsaKey(folder, "idp-k2")
    idp.keys = [k1]
    cap_jwk = gen_json["signing_jwk"]
    srv_port = free_port()

    auth_cfg = {
        "oidc": [{
            "name": "corp",
            "issuer": idp.issuer,
            "audiences": ["iceblood-api", "cli-app"],
            "allow_http": True,
            "algorithms": ["RS256"],
            "groups_claim": "groups",
            "tenant_claim": "tenant_id",
            "email_claim": "email",
        }],
        "api_keys": {
            "ib_cli_bot_secret_key": {
                "subject": "cli-bot",
                "tenant_id": "acme",
                "scopes": ["query:execute", "query:mutate", "transaction:manage"],
            }
        },
        "users": {
            "carol": {**hp_json, "scopes": ["query:execute"]},
        },
        "rules": [
            {"provider": "oidc:corp", "group": "analysts", "scopes": ["query:execute", "transaction:manage"]},
        ],
        "capability": {
            "issuer": "iceblood:e2e-cap",
            "audience": "iceblood-api",
            "ttl_seconds": 60,
            "signing_jwk": cap_jwk,
        },
        "browser_sso": {
            "profile": "corp",
            "client_id": "cli-app",
            "authorization_endpoint": f"{idp.issuer}/authorize",
            "token_endpoint": f"{idp.issuer}/token",
            "redirect_uri": f"http://127.0.0.1:{srv_port}/auth/browser/callback",
        },
        "temporary_passwords": {"ttl_seconds": 120, "max_credentials": 32},
    }
    cfg_path = os.path.join(folder, "auth.json")
    with open(cfg_path, "w") as f:
        json.dump(auth_cfg, f)

    for what, bad in [("an unknown key", {"acl": {}}), ("an unknown scope", {"rules": [{"scopes": ["query:admin"]}]}), ("nobody", {})]:
        bad_path = os.path.join(folder, "bad.json")
        with open(bad_path, "w") as f:
            json.dump(bad, f)
        got = subprocess.run([BIN, "serve", "--no-init", "--folder", data_dir, "--auth-config", bad_path, "--listen", "127.0.0.1:0"], capture_output=True, text=True, timeout=20)
        check(f"a file with {what} keeps the server from starting", got.returncode == 2 and "bad.json" in got.stderr, (got.returncode, got.stderr))

    srv = subprocess.Popen(
        [BIN, "serve", "--no-init", "--folder", data_dir, "--allow-writes",
         "--auth-config", cfg_path, "--listen", f"127.0.0.1:{srv_port}", "--queries", "2"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    atexit.register(lambda: (srv.terminate(), srv.wait(timeout=5)))

    # Wait for server ready
    ready = False
    for _ in range(100):
        try:
            st, _, _ = req(srv_port, "GET", "/v1/server")
            if st in (200, 401):
                ready = True
                break
        except OSError:
            time.sleep(0.1)
    check("iceblood serve started with --auth-config", ready)
    if not ready:
        sys.exit(1)

    now = int(time.time())
    alice_jwt = k1.sign({
        "iss": idp.issuer, "sub": "alice", "aud": "iceblood-api",
        "exp": now + 300, "iat": now,
        "tenant_id": "acme", "email": "alice@acme.com", "groups": ["analysts"],
        "scope": "query:admin",
    })
    bob_jwt = k1.sign({
        "iss": idp.issuer, "sub": "bob", "aud": "iceblood-api",
        "exp": now + 300, "iat": now,
        "tenant_id": "beta", "email": "bob@beta.io", "groups": ["analysts"],
    })

    # 4. OIDC live JWKS fetch + /v1/auth/whoami (external scope ignored)
    st, _, body = req(srv_port, "GET", "/v1/auth/whoami", {"Authorization": f"Bearer {alice_jwt}"})
    who = json.loads(body) if st == 200 else {}
    check("OIDC whoami resolves alice via live JWKS and ignores external admin scope",
          st == 200 and who.get("subject") == "alice" and who.get("tenant_id") == "acme"
          and "query:execute" in who.get("scopes", []) and "query:admin" not in who.get("scopes", []),
          (st, body))

    # 5. Unknown kid within JWKS refresh cooldown returns 401 without flooding IdP /keys
    alice_k2 = k2.sign({
        "iss": idp.issuer, "sub": "alice", "aud": "iceblood-api",
        "exp": now + 300, "iat": now, "tenant_id": "acme", "groups": ["analysts"],
    })
    st, _, _ = req(srv_port, "GET", "/v1/auth/whoami", {"Authorization": f"Bearer {alice_k2}"})
    check("OIDC unknown kid within refresh cooldown returns 401", st == 401, st)

    # 6. Who a query runs for, in the engine's process
    alice = {"Authorization": f"Bearer {alice_jwt}"}
    bob = {"Authorization": f"Bearer {bob_jwt}"}
    bot = {"Authorization": "Bearer ib_cli_bot_secret_key"}

    def query(who, sql):
        st, _, data = req(srv_port, "POST", "/v1/query", who, sql.encode())
        return st, data

    st, data = query(alice, "SELECT current_user, iceblood_principal_tenant()")
    check("an engine knows the caller", st == 200 and b"alice" in data and b"acme" in data, (st, data[:200]))
    st, data = query(alice, "SELECT email FROM customers ORDER BY id")
    check("a caller with query:execute reads", st == 200 and b"bob@beta.io" in data, (st, data[:300]))
    for sql in ["DELETE FROM customers", "EXPLAIN ANALYZE DELETE FROM customers", "INSERT INTO customers VALUES (9, 'x', 'y')", "CREATE TABLE t (a INT)", "DROP TABLE customers"]:
        st, data = query(alice, sql)
        check(f"a caller without query:mutate can't {sql.split(' FROM')[0].split(' VALUES')[0]}", st == 403 and b"42501" in data, (st, data[:200]))
    st, data = query(alice, "SELECT count(*) + 1000 AS n FROM customers")
    check("nothing changed", st == 200 and (1003).to_bytes(8, "little") in data, (st, data))
    query(bot, "CREATE TABLE log (who TEXT)")
    st, data = query(bot, "INSERT INTO log SELECT current_user")
    check("a caller with query:mutate writes", st == 200, (st, data[:200]))
    st, data = query(bot, "SELECT who FROM log")
    check("current_user in a change is the caller", st == 200 and b"cli-bot" in data, (st, data[:200]))

    # Equal queries that run at the same time are run once, but never for two callers.
    wrong = []

    def twin(who, own, other):
        st, data = query(who, "SELECT iceblood_principal_subject() AS s, (SELECT sum(range) FROM range(30000000)) AS n")
        if st != 200 or own not in data or other in data:
            wrong.append((st, data[:300]))
    for _ in range(4):
        pair = [threading.Thread(target=twin, args=a) for a in [(alice, b"alice", b"bob"), (bob, b"bob", b"alice")] * 2]
        [t.start() for t in pair]
        [t.join() for t in pair]
    check("equal queries of two callers have their own answers", not wrong, wrong[:2])

    # A query that runs belongs to its caller, though it came through the line.
    ended = []
    runs = threading.Thread(target=lambda: ended.append(req(srv_port, "POST", "/v1/query", {**alice, "Iceblood-Query-Id": "hers"}, b"SELECT sum(range) FROM range(300000000)")[0]))
    runs.start()
    while runs.is_alive() and req(srv_port, "GET", "/v1/query/hers", alice)[0] != 200:
        pass
    seen = [req(srv_port, m, "/v1/query/hers", bob)[0] for m in ("GET", "DELETE")]
    runs.join()
    check("others can neither see nor cancel a query that runs", seen == [404, 404] and ended == [200], (seen, ended))

    st, _, tbls = req(srv_port, "GET", "/v1/tables", alice)
    check("GET /v1/tables lists the tables", st == 200 and b"customers" in tbls, (st, tbls))

    # At /mcp
    def tool(who, name, args):
        heads = {**who, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        st, got, data = req(srv_port, "POST", "/mcp", heads, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}).encode())
        heads["MCP-Protocol-Version"] = "2025-06-18"
        if "Mcp-Session-Id" in got:
            heads["Mcp-Session-Id"] = got["Mcp-Session-Id"]
        return req(srv_port, "POST", "/mcp", heads, json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": args}}).encode())
    st, _, data = tool(alice, "query", {"sql": "SELECT current_user AS u"})
    check("a query at /mcp knows its caller", st == 200 and b"alice" in data, (st, data[:400]))
    st, _, data = tool(alice, "query", {"sql": "DELETE FROM customers"})
    st2, data2 = query(alice, "SELECT count(*) + 1000 AS n FROM customers")
    check("nor does it change anything without query:mutate", (1003).to_bytes(8, "little") in data2, (st, data[:400]))

    # 7. ES256 Capability exchange + non-chaining
    st, hdrs, body = req(srv_port, "POST", "/auth/token", {"Authorization": f"Bearer {alice_jwt}"})
    cap_resp = json.loads(body) if st == 200 else {}
    cap_tok = cap_resp.get("access_token", "")
    check("POST /auth/token mints ES256 capability with Cache-Control: no-store",
          st == 200 and len(cap_tok.split(".")) == 3 and "no-store" in hdrs.get("Cache-Control", ""),
          (st, hdrs, body))
    st, _, _ = req(srv_port, "POST", "/auth/token", {"Authorization": f"Bearer {cap_tok}"})
    check("capability token cannot chain to mint another capability (403)", st == 403, st)

    # 8. Passwords: carol's, and one for a few minutes
    st, _, body = req(srv_port, "POST", "/auth/temporary-password", {"Authorization": f"Bearer {alice_jwt}"})
    ts = json.loads(body) if st == 200 else {}
    check("POST /auth/temporary-password gives a user and a password",
          st == 200 and ts.get("username", "").startswith("tmp_"), (st, body))
    basic_temp = base64.b64encode(f"{ts['username']}:{ts['password']}".encode()).decode()
    st, _, body = req(srv_port, "GET", "/v1/auth/whoami", {"Authorization": f"Basic {basic_temp}"})
    check("which is alice too",
          st == 200 and json.loads(body).get("subject") == "alice", (st, body))

    basic_carol = base64.b64encode(b"carol:s3cret!pass").decode()
    st, _, body = req(srv_port, "GET", "/v1/auth/whoami", {"Authorization": f"Basic {basic_carol}"})
    check("a user from `iceblood auth hash-password` signs in",
          st == 200 and json.loads(body).get("subject") == "carol", (st, body))

    # Many at once: checking one takes long, and once is enough.
    many = []
    crowd = [threading.Thread(target=lambda: many.append(req(srv_port, "GET", "/v1/auth/whoami", {"Authorization": f"Basic {basic_carol}"})[0])) for _ in range(32)]
    [t.start() for t in crowd]
    [t.join() for t in crowd]
    check("32 clients sign in with it at once", many == [200] * 32, many)
    st, _, _ = req(srv_port, "POST", "/v1/query", {"Authorization": f"Basic {basic_carol}", "Origin": "https://evil.example"}, b"SELECT 1")
    check("a page of another site can't use the browser's password (403)", st == 403, st)

    # 9. Full Browser SSO flow (/auth/browser/start -> callback -> /auth/browser/token -> renewal)
    verifier = b64u(os.urandom(32))
    challenge = b64u(hashlib.sha256(verifier.encode()).digest())
    st, _, body = req(srv_port, "POST", "/auth/browser/start", {}, json.dumps({"code_challenge": challenge}).encode())
    started = json.loads(body) if st == 200 else {}
    st2, _, body2 = req(srv_port, "POST", "/auth/browser/start", {}, json.dumps({"code_challenge": '");alert(1);//' + "a" * 30, "loopback_port": 9}).encode())
    check("a challenge that isn't one is refused", 400 <= st2 < 500, (st2, body2))
    auth_url = started.get("authorization_url", "")
    qs = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(auth_url).query))
    check("POST /auth/browser/start returns authorization_url with state/nonce/PKCE",
          st == 200 and "state" in qs and "nonce" in qs and "code_challenge" in qs, (st, body))

    # Simulate IdP login issuing auth code bound to provider PKCE challenge + nonce
    idp_code = "code_e2e_123"
    id_tok = k1.sign({
        "iss": idp.issuer, "sub": "alice", "aud": "cli-app", "nonce": qs["nonce"],
        "exp": now + 600, "iat": now, "tenant_id": "acme", "groups": ["analysts"],
    })
    idp.codes[idp_code] = {"challenge": qs["code_challenge"], "id_token": id_tok}

    # Hit /auth/browser/callback as browser would
    cb_path = f"/auth/browser/callback?code={urllib.parse.quote(idp_code)}&state={urllib.parse.quote(qs['state'])}"
    st, hdrs, html = req(srv_port, "GET", cb_path)
    m = re.search(r"<strong>([A-Z0-9]{4}-[A-Z0-9]{4})</strong>", html.decode())
    check("GET /auth/browser/callback exchanges IdP code and returns 40-bit Crockford code",
          st == 200 and m is not None and "no-store" in hdrs.get("Cache-Control", ""), (st, html[:300]))
    confirm_code = m.group(1) if m else ""

    # Confirm via /auth/browser/token
    st, _, body = req(srv_port, "POST", "/auth/browser/token", {}, json.dumps({
        "login_id": started["login_id"], "code_verifier": verifier, "confirmation_code": confirm_code,
    }).encode())
    btok = json.loads(body) if st == 200 else {}
    check("POST /auth/browser/token confirms PKCE + Crockford code and mints capability",
          st == 200 and len(btok.get("access_token", "").split(".")) == 3, (st, body))

    # Renew via /auth/browser/token without confirmation_code
    st, _, body = req(srv_port, "POST", "/auth/browser/token", {}, json.dumps({
        "login_id": started["login_id"], "code_verifier": verifier,
    }).encode())
    check("POST /auth/browser/token renews confirmed Browser SSO session", st == 200 and "access_token" in json.loads(body), (st, body))

    # 10. Multi-process transaction ownership isolation (including statement execution)
    st, _, body = req(srv_port, "POST", "/v1/transaction", {"Authorization": f"Bearer {alice_jwt}"})
    tx = json.loads(body).get("id", "") if st == 200 else ""
    check("POST /v1/transaction succeeds for Alice", st == 200 and len(tx) > 0, (st, body))
    st, _, _ = req(srv_port, "POST", "/v1/query", {"Authorization": f"Bearer {bob_jwt}", "Iceblood-Transaction": tx}, b"SELECT 1")
    check("Bob cannot execute a statement inside Alice's transaction (404)", st == 404, st)
    st, _, _ = req(srv_port, "POST", "/v1/transaction/commit", {"Authorization": f"Bearer {bob_jwt}", "Iceblood-Transaction": tx})
    check("Bob cannot commit Alice's transaction (404)", st == 404, st)
    st, _, _ = req(srv_port, "POST", "/v1/transaction/rollback", {"Authorization": f"Bearer {alice_jwt}", "Iceblood-Transaction": tx})
    check("Alice can roll back her own transaction (200)", st == 200, st)

    # 11. Adversarial header spoofing, metadata leaks, and Basic brute-force 429
    forged_hdr = b64u(json.dumps({
        "id": "local~root", "sub": "root", "prov": "local", "kind": "human",
        "meth": "local_password", "ten": "all", "email": "root@local",
        "bind": "0" * 64, "groups": [], "scopes": ["query:execute", "query:mutate"],
    }).encode())
    st, _, _ = req(srv_port, "GET", "/v1/auth/whoami", {"Iceblood-Principal": forged_hdr})
    check("forged Iceblood-Principal without credentials rejected (401)", st == 401, st)
    st, _, data = req(srv_port, "POST", "/v1/query", {"Authorization": f"Bearer {alice_jwt}", "Iceblood-Principal": forged_hdr}, b"SELECT current_user, iceblood_principal_tenant()")
    check("front overwrites client-supplied Iceblood-Principal before reaching engine",
          st == 200 and b"alice" in data and b"root" not in data, (st, data[:200]))

    # Duplicate query params on /auth/browser/callback rejected (400)
    st, _, _ = req(srv_port, "GET", "/auth/browser/callback?code=a&code=b&state=x")
    check("duplicate code param on /auth/browser/callback rejected (400)", st == 400, st)

    # HTTP Basic brute-force throttling triggers 429
    bad_carol = base64.b64encode(b"carol:wrongpassword").decode()
    saw_429 = False
    for _ in range(8):
        st, _, _ = req(srv_port, "GET", "/v1/auth/whoami", {"Authorization": f"Basic {bad_carol}"})
        if st == 429:
            saw_429 = True
            break
    check("repeated failed Basic logins trigger 429 Too Many Requests", saw_429)

    # 12. Real `iceblood login --no-open` CLI end-to-end flow + 0600 permissions + no-overwrite guard
    sess_path = os.path.join(folder, "session.json")
    login_proc = subprocess.Popen(
        [BIN, "login", "--no-open", "--endpoint", f"http://127.0.0.1:{srv_port}", "--output", sess_path],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    cli_auth_url = ""
    while True:
        line = login_proc.stderr.readline()
        if not line:
            break
        if "http://" in line or "https://" in line:
            cli_auth_url = line.strip()
            break
    cli_qs = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(cli_auth_url).query))
    cli_code = "code_cli_456"
    idp.codes[cli_code] = {
        "challenge": cli_qs.get("code_challenge", ""),
        "id_token": k1.sign({
            "iss": idp.issuer, "sub": "alice", "aud": "cli-app", "nonce": cli_qs.get("nonce", ""),
            "exp": now + 600, "iat": now, "tenant_id": "acme", "groups": ["analysts"],
        }),
    }
    st, _, cb_html = req(srv_port, "GET", f"/auth/browser/callback?code={cli_code}&state={urllib.parse.quote(cli_qs.get('state', ''))}")
    cm = re.search(r"<strong>([A-Z0-9]{4}-[A-Z0-9]{4})</strong>", cb_html.decode())
    cli_confirm = cm.group(1) if cm else ""
    login_proc.stdin.write(cli_confirm + "\n")
    login_proc.stdin.flush()
    login_proc.stdin.close()
    rc = login_proc.wait(timeout=15)
    sess = json.loads(open(sess_path).read()) if rc == 0 and os.path.exists(sess_path) else {}
    mode_ok = True if os.name == "nt" else ((os.stat(sess_path).st_mode & 0o777) == 0o600 if os.path.exists(sess_path) else False)
    check("`iceblood login --no-open` completes Browser SSO and writes 0600 session JSON",
          rc == 0 and mode_ok and len(sess.get("access_token", "").split(".")) == 3,
          (rc, mode_ok, sess))
    if sess.get("access_token"):
        st, _, body = req(srv_port, "GET", "/v1/auth/whoami", {"Authorization": f"Bearer {sess['access_token']}"})
        check("capability token written by `iceblood login` authenticates /v1/auth/whoami",
              st == 200 and json.loads(body).get("subject") == "alice", (st, body))
    dup_login = subprocess.run(
        [BIN, "login", "--no-open", "--endpoint", f"http://127.0.0.1:{srv_port}", "--output", sess_path],
        capture_output=True, text=True,
    )
    check("`iceblood login` refuses to overwrite an existing session file (exit 2)", dup_login.returncode == 2, dup_login.returncode)

    if failed:
        print(f"FAILED: {failed} check(s)", file=sys.stderr)
        sys.exit(1)
    print("ALL AUTH E2E CHECKS PASSED")


if __name__ == "__main__":
    run()
