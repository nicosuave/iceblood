"""Asks /mcp of `iceblood serve` with access tokens of an identity provider that runs here. See README.md. Needs openssl."""
import atexit, base64, http.client, http.server, json, os, socket, subprocess, sys, tempfile, threading, time

BIN = os.path.abspath(sys.argv[1])
READ, WRITE, KNOWN = "iceblood.read", "iceblood.write", "/.well-known/oauth-protected-resource"
META, NOW = "io.modelcontextprotocol/", "2026-07-28"
failed = 0


def check(what, ok, got=""):
    global failed
    if not ok: failed += 1
    print(("ok    " if ok else "WRONG ") + what + ("" if ok else f": {str(got)[:600]}"), flush=True)


def b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def openssl(*a, given=b""): return subprocess.run(["openssl", *a], input=given, capture_output=True, check=True).stdout


def free():
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


class Key:
    def __init__(self, folder, kid):
        self.kid, self.path = kid, os.path.join(folder, kid + ".pem")
        openssl("genrsa", "-out", self.path, "2048")
        self.n = bytes.fromhex(openssl("rsa", "-in", self.path, "-noout", "-modulus").decode().split("=")[1].strip())

    def public(self): return {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": self.kid, "n": b64(self.n), "e": "AQAB"}

    def sign(self, claims, **head):
        text = b64(json.dumps({"alg": "RS256", "typ": "at+jwt", "kid": self.kid, **head}).encode()) + "." + b64(json.dumps(claims).encode())
        return text + "." + b64(openssl("dgst", "-sha256", "-sign", self.path, given=text.encode()))


class Provider(http.server.ThreadingHTTPServer):
    """Only what a resource server needs of one: its description and its public keys."""
    def __init__(self, port, path=""):
        self.issuer, self.keys, self.asked, self.lies = f"http://127.0.0.1:{port}{path}", [], [], False
        super().__init__(("127.0.0.1", port), Provider.Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            p = self.server
            p.asked.append(self.path)
            path = p.issuer.split("/", 3)[3] if p.issuer.count("/") > 2 else ""
            # A path makes it one that only OpenID Connect describes, as Keycloak's realms.
            at = f"/{path}/.well-known/openid-configuration" if path else "/.well-known/oauth-authorization-server"
            body = {at: {"issuer": "https://other.example" if p.lies else p.issuer, "jwks_uri": f"http://127.0.0.1:{p.server_port}/keys"}, "/keys": {"keys": [k.public() for k in p.keys]}}.get(self.path)
            out = json.dumps(body or {}).encode()
            self.send_response(200 if body else 404); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

        def log_message(self, *a): pass


class Server:
    def __init__(self, folder, books, issuer, *args, token=""):
        self.port, self.public = free(), "https://sql.example.com"
        self.log = open(os.path.join(books, f"log{self.port}"), "w+")
        env = {**os.environ, "ICEBLOOD_TOKEN": token}
        self.p = subprocess.Popen([BIN, "serve", "--no-init", "--folder", folder, "--listen", f"127.0.0.1:{self.port}", "--queries", "2", "--oauth-issuer", issuer, "--public-url", self.public, *args], stderr=self.log, stdout=self.log, env=env)
        atexit.register(self.p.kill)
        for _ in range(200):
            try: socket.create_connection(("127.0.0.1", self.port)).close(); break
            except OSError: time.sleep(.05)

    def ask(self, method, path, body=None, headers={}):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request(method, path, body, headers)
        r = c.getresponse(); text = r.read().decode(errors="replace"); c.close()
        return r.status, text, r.headers.get("WWW-Authenticate") or ""

    def post(self, token, method, tasks=False, **params):
        params["_meta"] = {META + "protocolVersion": NOW, META + "clientCapabilities": {"extensions": {META + "tasks": {}}} if tasks else {}}
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": NOW, "Mcp-Method": method}
        if (n := params.get("name") or params.get("uri") or params.get("taskId")): h["Mcp-Name"] = n
        if token: h["Authorization"] = "Bearer " + token
        st, text, more = self.ask("POST", "/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}), h)
        events = [json.loads(x[6:]) for x in text.splitlines() if x.startswith("data: ")]
        return st, events[-1] if events else json.loads(text), more

    def tool(self, token, name, tasks=False, **a): return self.post(token, "tools/call", tasks, name=name, arguments=a)

    def close(self):
        self.p.terminate(); self.p.wait(10)
        self.log.seek(0)
        return self.log.read()


def main(folder, books):
    first, second, stranger = (Key(books, k) for k in ("first", "second", "stranger"))
    idp = Provider(free(), "/realms/test")
    idp.keys = [first]
    s = Server(folder, books, idp.issuer, "--allow-writes", "--notebooks", books, token="sesame")

    def claims(**more): return {k: v for k, v in {"iss": idp.issuer, "aud": s.public + "/mcp", "sub": "ada", "client_id": "c1", "scope": READ, "iat": int(time.time()), "exp": int(time.time()) + 300, **more}.items() if v is not None}

    for path in (KNOWN, KNOWN + "/mcp"):
        st, text, _ = s.ask("GET", path)
        m = json.loads(text)
        check("metadata at " + path, st == 200 and m["resource"] == s.public + "/mcp" and m["authorization_servers"] == [idp.issuer] and m["scopes_supported"] == [READ, WRITE] and m["bearer_methods_supported"] == ["header"], (st, text))
    st, _, why = s.post("", "tools/list")
    check("no token", st == 401 and f'resource_metadata="{s.public}{KNOWN}/mcp"' in why and f'scope="{READ} {WRITE}"' in why and "error" not in why, (st, why))

    reads, writes = first.sign(claims()), first.sign(claims(scope=f"openid {READ} {WRITE}"))
    st, r, _ = s.tool(reads, "query", sql="SELECT count(*) FROM orders")
    check("a query with a token", st == 200 and (r["result"].get("structuredContent") or {}).get("rows") == [[50]], (st, r))
    check("the provider was found by OpenID Connect's address", "/realms/test/.well-known/openid-configuration" in idp.asked, idp.asked)
    st, r, _ = s.tool("sesame", "query", sql="SELECT 1")
    check("the server's own token still counts", st == 200 and "result" in r, (st, r))

    none = b64(b'{"alg":"none","typ":"JWT"}') + "." + b64(json.dumps(claims()).encode()) + "."
    parts = reads.split(".")
    for what, t in [
        ("expired", first.sign(claims(exp=int(time.time()) - 120))), ("without an end", first.sign(claims(exp=None))), ("not valid yet", first.sign(claims(nbf=int(time.time()) + 600))),
        ("for another server", first.sign(claims(aud="https://other.example/mcp"))), ("for nobody", first.sign(claims(aud=None))), ("of another issuer", first.sign(claims(iss="https://other.example"))),
        ("without a signature", none), ("with changed claims", ".".join([parts[0], b64(json.dumps(claims(scope=WRITE)).encode()), parts[2]])),
        ("signed by a stranger under a known name", stranger.sign(claims(), kid="first")), ("that is an ID token", first.sign(claims(), typ="id_token+jwt")), ("that is no token", "x.y.z"),
    ]:
        st, r, why = s.tool(t, "query", sql="SELECT 1")
        check("refused: a token " + what, st == 401 and 'error="invalid_token"' in why and "resource_metadata=" in why, (st, r, why))
    st, r, why = s.tool(first.sign(claims(scope="openid")), "query", sql="SELECT 1")
    check("refused: a token without a scope of ours", st == 403 and 'error="insufficient_scope"' in why, (st, r, why))
    st, r, _ = s.tool(first.sign(claims(aud=["x", s.public + "/mcp"], scope=None, scp=[READ])), "query", sql="SELECT 1")
    check("several audiences, and scopes as a list", st == 200, (st, r))

    open(os.path.join(books, "b.sql"), "w").write("SELECT 1 AS a;\n")
    for name, a in [("execute", {"sql": "CREATE TABLE no (a INT)"}), ("create_notebook", {"notebook": "n.sql", "cells": []}), ("edit_notebook", {"notebook": "b.sql", "edits": []})]:
        st, r, why = s.tool(reads, name, **a)
        check(f"{name} takes the write scope", st == 403 and 'error="insufficient_scope"' in why and f'scope="{READ} {WRITE}"' in why, (st, r, why))
    st, r, _ = s.tool(reads, "query", sql="CREATE TABLE no (a INT)")
    check("query doesn't change anything", st == 200 and r["result"].get("isError"), (st, r))
    st, r, _ = s.tool(writes, "execute", sql="CREATE TABLE yes AS SELECT 1 AS a")
    check("execute with it", st == 200 and not r["result"].get("isError"), (st, r))
    open(os.path.join(books, "w.sql"), "w").write("CREATE TABLE sneaky AS SELECT 1 AS a;\n")
    st, r, _ = s.tool(reads, "run_notebook", notebook="w.sql")
    check("run_notebook changes nothing without it", st == 200 and WRITE in json.dumps(r), (st, r))
    st, r, _ = s.tool(writes, "query", sql="SELECT count(*) FROM sneaky")
    check("and hasn't", r["result"].get("isError"), r)

    st, r, _ = s.tool(reads, "query", tasks=True, sql="SELECT count(*) FROM range(100000000000) t(a) WHERE (a * 7 + 3) % 11 = 4")
    task = r.get("result", {}).get("taskId") or r.get("result", {}).get("task", {}).get("taskId")
    check("a long query becomes a task", st == 200 and task, r)
    if task:
        for what, t in [("another user", first.sign(claims(sub="bob"))), ("another client", first.sign(claims(client_id="c2"))), ("nobody known", first.sign(claims(sub=None))), ("the server's own token", "sesame")]:
            for m in ("tasks/get", "tasks/cancel"):
                st, r, _ = s.post(t, m, True, taskId=task)
                check(f"{m} of somebody else's task as {what}", "error" in r, r)
        st, r, _ = s.post(first.sign(claims(jti="new")), "tasks/get", True, taskId=task)
        check("its owner sees it, with a new token too", r.get("result", {}).get("status") == "working", r)
        s.post(reads, "tasks/cancel", True, taskId=task)

    for what, t, want in [("a token of the provider", reads, 401), ("none", "", 401), ("the server's own", "sesame", 200)]:
        st, _, _ = s.ask("POST", "/v1/query", "SELECT 1", {"Authorization": "Bearer " + t} if t else {})
        check(f"/v1/query with {what}: {want}", st == want, st)

    n = len(idp.asked)
    began = time.time()
    codes = {s.tool(stranger.sign(claims()), "query", sql="SELECT 1")[0] for _ in range(8)}
    check("unknown keys don't flood the provider", codes == {401} and len(idp.asked) - n <= 3 and time.time() - began < 8, (codes, idp.asked[n:], time.time() - began))
    log = s.close()
    check("no token in the log", not any(x in log for x in (reads.split(".")[2], "sesame")), log)

    # A provider that starts late, changes its keys, and one that says it is another.
    port = free()
    s = Server(folder, books, f"http://127.0.0.1:{port}")
    st, _, why = s.tool(first.sign(claims(iss=f"http://127.0.0.1:{port}")), "query", sql="SELECT 1")
    check("without the provider nobody gets in", st == 401, (st, why))
    st, text, _ = s.ask("POST", "/v1/query", "SELECT 1")
    check("nor to /v1 without ICEBLOOD_TOKEN", st == 401, (st, text))
    st, text, _ = s.ask("GET", KNOWN)
    check("without --allow-writes there is no write scope", json.loads(text)["scopes_supported"] == [READ] and f'scope="{READ}"' in why, (text, why))
    log = s.close()
    check("and the log says why", f"no new keys from http://127.0.0.1:{port}" in log, log)
    liar = Provider(free()); liar.keys, liar.lies = [first], True
    s = Server(folder, books, liar.issuer)
    st, _, _ = s.tool(first.sign(claims(iss=liar.issuer)), "query", sql="SELECT 1")
    log = s.close()
    check("a provider under another's name", st == 401 and "names another issuer" in log, (st, log))
    if "--slow" in sys.argv:
        turn = Provider(free()); turn.keys = [first]
        s = Server(folder, books, turn.issuer)
        mine = lambda k: k.sign(claims(iss=turn.issuer))
        a = s.tool(mine(first), "query", sql="SELECT 1")[0]
        turn.keys = [second]
        time.sleep(31)
        b, c = s.tool(mine(second), "query", sql="SELECT 1")[0], s.tool(mine(first), "query", sql="SELECT 1")[0]
        check("changed keys: the new one counts at once, and the old one no more", (a, b, c) == (200, 200, 401), (a, b, c))
        s.close()

    for what, args in [("an issuer without a public address", ["--oauth-issuer", "https://id.example"]), ("an issuer over plain HTTP", ["--oauth-issuer", "http://id.example", "--public-url", "https://a.example"]), ("an audience without an issuer", ["--oauth-audience", "x"])]:
        p = subprocess.run([BIN, "serve", "--no-init", "--listen", "127.0.0.1:0", *args], capture_output=True, text=True, timeout=20)
        check("refused: " + what, p.returncode == 2, p)


with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as books:
    s = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "execute", "arguments": {"sql": "CREATE TABLE orders AS SELECT a FROM range(50) t(a)"}, "_meta": {META + "protocolVersion": NOW, META + "clientCapabilities": {}}}}
    with subprocess.Popen([BIN, "mcp", "--no-init", "--folder", folder, "--allow-writes"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as p:
        p.stdin.write(json.dumps(s) + "\n"); p.stdin.flush(); p.stdout.readline()
    main(folder, books)
print("all right" if not failed else f"{failed} wrong")
sys.exit(failed > 0)
