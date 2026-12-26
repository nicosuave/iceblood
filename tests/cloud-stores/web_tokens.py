"""Reads files from web servers with the tokens and headers of secrets of TYPE http, and checks which requests carry them: only
those to the servers and paths in a SCOPE, also after redirects.

    web_tokens.py ICEBLOOD"""
import http.server
import subprocess
import sys
import threading

FILES = {"/data/a.csv": b"i\n1\n2\n3\n", "/other/a.csv": b"i\n4\n5\n", "/data/a b.csv": b"i\n6\n"}
seen = []


class Web(http.server.BaseHTTPRequestHandler):
    """/open/.. has the files for anyone, /to/PORT/HOST/.. sends a reader to another server, and the rest needs the token."""
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        port = self.server.server_address[1]
        carried = self.headers.get("Authorization", "") + "|" + self.headers.get("X-Team", "")
        seen.append((port, self.path, carried))
        path = self.path.replace("%20", " ").split("?")[0]
        if path.startswith("/to/"):
            _, _, to, host, rest = path.split("/", 4)
            return self.answer(302, b"", {"Location": f"http://{host}:{to}/{rest}"})
        free = path.startswith("/open/")
        body = FILES.get(path[5:] if free else path)
        if body is None:
            return self.answer(404, b"")
        if not free and carried.split("|")[0] != "Bearer tok-en/123" and carried.split("|")[1] != "blue sky":
            return self.answer(401, b"")
        asked = self.headers.get("Range")
        if not asked:
            return self.answer(200, body)
        first, last = asked.split("=")[1].split("-")
        n = len(body)
        a, b = (max(0, n - int(last)), n - 1) if not first else (int(first), min(n - 1, int(last or n - 1)))
        if a >= n:
            return self.answer(416, b"", {"Content-Range": f"bytes */{n}"})
        self.answer(206, body[a:b + 1], {"Content-Range": f"bytes {a}-{b}/{n}"})

    do_HEAD = do_GET

    def answer(self, status, body, heads={}):
        self.send_response(status)
        for k, v in heads.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(body)

    def log_message(self, *_):
        pass


def serve():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Web)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s.server_address[1]


one, two = serve(), serve()
A, B = f"http://127.0.0.1:{one}", f"http://127.0.0.1:{two}"
TOKEN, TEAM = "BEARER_TOKEN 'tok-en/123'", "EXTRA_HTTP_HEADERS MAP {'X-Team': 'blue sky'}"
bad = n = 0


def ask(sql):
    seen.clear()
    r = subprocess.run([sys.argv[1], "--no-init", sql], capture_output=True, text=True, timeout=60)
    return r.stdout + r.stderr


def check(name, sql, want, allowed):
    """`want` is part of what is printed, and `allowed` says for a port and a path whether a request may carry anything."""
    global bad, n
    n += 1
    got = ask(sql)
    told = [s for s in seen if s[2] != "|" and not allowed(s[0], s[1])]
    leaks = "tok-en" in got or "blue sky" in got
    if want not in got or told or leaks:
        bad += 1
        print(f"FAIL {name}\n     want {want}\n     got  {got[:400]!r} {told} {'LEAK' if leaks else ''}")


def secret(what, scope, name="s"):
    return f"CREATE SECRET {name} (TYPE http, {what}, SCOPE '{scope}'); "


def total(url):
    return f"SELECT sum(i) + 1000 AS s FROM read_csv('{url}')"


none, first = lambda p, path: False, lambda p, path: p == one
for what in [TOKEN, TEAM]:
    check("a server", secret(what, A) + total(f"{A}/data/a.csv"), "1006", first)
    check("a server and a slash", secret(what, A + "/") + total(f"{A}/data/a.csv"), "1006", first)
    check("a path", secret(what, A + "/data/") + total(f"{A}/data/a.csv"), "1006", first)
    check("a file", secret(what, A + "/data/a.csv") + total(f"{A}/data/a.csv"), "1006", first)
    check("a file with a space", secret(what, A + "/data/a b") + total(f"{A}/data/a b.csv"), "1006", first)
    check("all servers", secret(what, "http://") + total(f"{B}/data/a.csv"), "1006", lambda p, path: True)
    check("no secret", total(f"{A}/data/a.csv"), "401", none)
    check("another path", secret(what, A + "/data/") + total(f"{A}/other/a.csv"), "401", none)
    check("another port", secret(what, A) + total(f"{B}/data/a.csv"), "401", none)
    check("the start of a port", secret(what, A[:-1]) + total(f"{A}/data/a.csv"), "401", none)
    check("another host", secret(what, f"http://localhost:{one}") + total(f"{A}/data/a.csv"), "401", none)
    check("another scheme", secret(what, f"https://127.0.0.1:{one}") + total(f"{A}/data/a.csv"), "401", none)
    check("https alone", secret(what, "https://") + total(f"{A}/data/a.csv"), "401", none)
    check("a user's name", secret(what, A) + total(f"{A}@127.0.0.1:{two}/data/a.csv"), "", none)
    check("open files", secret(what, A + "/data/") + total(f"{A}/open/data/a.csv"), "1006", none)
    check("sent elsewhere", secret(what, A) + total(f"{A}/to/{two}/127.0.0.1/data/a.csv"), "401", first)
    check("sent to open files", secret(what, A) + total(f"{A}/to/{two}/127.0.0.1/open/data/a.csv"), "1006", first)
    check("sent to another name", secret(what, A) + total(f"{A}/to/{one}/localhost/data/a.csv"), "401", lambda p, path: path.startswith("/to/"))
    check("sent back", secret(what, A) + total(f"{A}/to/{two}/127.0.0.1/to/{one}/127.0.0.1/data/a.csv"), "1006", first)
    check("sent out of the path", secret(what, A + "/to/") + total(f"{A}/to/{one}/127.0.0.1/data/a.csv"), "401", lambda p, path: path.startswith("/to/"))
    check("sent elsewhere without a secret", total(f"{A}/to/{two}/127.0.0.1/open/data/a.csv"), "1006", none)
    check("dropped", secret(what, A) + "DROP SECRET s; " + total(f"{A}/data/a.csv"), "401", none)
    check("the longest scope", f"CREATE SECRET w (TYPE http, BEARER_TOKEN 'wrong', SCOPE '{A}'); " + secret(what, A + "/data") + total(f"{A}/data/a.csv"), "1006", first)
    check("a store's secret beside it", "CREATE SECRET k (TYPE s3, KEY_ID 'a', SECRET 'b'); " + secret(what, A) + total(f"{A}/data/a.csv"), "1006", first)
    check("listed", secret(what, A) + "SELECT secret_string FROM duckdb_secrets()", "redacted", none)

for what, want in [
    (TOKEN, "needs a SCOPE"),
    (TEAM, "needs a SCOPE"),
    (f"{TOKEN}, SCOPE 'example.com'", "is the start of a URL"),
    (f"{TOKEN}, SCOPE 's3://b'", "is the start of a URL"),
    (f"{TOKEN}, SCOPE 'https://tok-en@example.com'", "user's name"),
    (f"{TOKEN}, SCOPE 'https://h:x'", "isn't the start of a URL"),
    (f"{TOKEN}, VERIFY_SSL false, SCOPE '{A}'", "always verified"),
    (f"{TOKEN}, HTTP_PROXY 'http://p', SCOPE '{A}'", "HTTP_PROXY"),
    (f"{TOKEN}, \"tok-en\" 'x', SCOPE '{A}'", "isn't known"),
    (f"EXTRA_HTTP_HEADERS 'x', SCOPE '{A}'", "is a map"),
    (f"EXTRA_HTTP_HEADERS MAP {{'Host': 'x'}}, SCOPE '{A}'", "can't set the header host"),
    (f"EXTRA_HTTP_HEADERS MAP {{'X: y': 'x'}}, SCOPE '{A}'", "can only have letters"),
    (f"{TOKEN}, EXTRA_HTTP_HEADERS MAP {{'authorization': 'x'}}, SCOPE '{A}'", "BEARER_TOKEN is sent"),
    (f"EXTRA_HTTP_HEADERS MAP {{'X-Team': 'blue\r\nX-Other: sky'}}, SCOPE '{A}'", "hold characters"),
    (f"BEARER_TOKEN 'tok\r\nX-Other: sky', SCOPE '{A}'", "hold characters"),
]:
    check(what, f"CREATE SECRET (TYPE http, {what}); " + total(f"{A}/data/a.csv"), want, none)
print(f"{n} checks, {bad} wrong")
sys.exit(bad > 0)
