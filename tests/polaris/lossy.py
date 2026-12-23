"""A proxy before a REST catalog that spoils commits.

    lossy.py PORT CATALOG_URL [SHARE [SEED]]

Of the requests that change tables, SHARE (0.3) go wrong, each in one of these ways at random:

    lost     the change is made, but the connection breaks before the answer
    error    the change is made, and the answer is 500, 502 or 504
    blind    like lost, and for the next half second the catalog answers nothing about any table
    late     the connection breaks at once, and the change is made up to a second later
    refused  the change isn't made, and the answer is 503
    cut      the change isn't made, and the connection breaks
    slow     the change is made and answered, but half a second late

`GET /_lossy` tells how often each happened. `POST /_lossy/SHARE` sets the share.
"""
import http.client, json, random, re, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

port, back = int(sys.argv[1]), urlsplit(sys.argv[2])
share = float(sys.argv[3]) if len(sys.argv) > 3 else 0.3
rnd = random.Random(int(sys.argv[4]) if len(sys.argv) > 4 else 1)
ways = ["lost", "error", "blind", "late", "refused", "cut", "slow"]
done, blind_until, lock = {w: 0 for w in ways}, 0.0, threading.Lock()
CHANGES = re.compile(r"/namespaces/[^/]+/tables(/[^/]+)?$|/transactions/commit$|/tables/rename$")


class Lossy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def forward(self, body):
        c = http.client.HTTPConnection(back.hostname, back.port, timeout=60)
        c.request(self.command, self.path, body, {k: v for k, v in self.headers.items() if k.lower() not in ("host", "connection")})
        r = c.getresponse(); data = r.read(); c.close()
        return r.status, [(k, v) for k, v in r.getheaders() if k.lower() not in ("transfer-encoding", "content-length", "connection")], data

    def answer(self, status, headers, data):
        self.send_response(status)
        for k, v in headers: self.send_header(k, v)
        self.send_header("Content-Length", str(len(data))); self.end_headers()
        if self.command != "HEAD": self.wfile.write(data)

    def hang_up(self):
        self.close_connection = True
        self.connection.close()

    def go(self):
        global share, blind_until
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path.startswith("/_lossy"):
            if self.command == "POST": share = float(self.path.split("/")[-1])
            return self.answer(200, [], json.dumps(done).encode())
        path = self.path.split("?")[0]
        if self.command == "GET" and "/tables/" in path and time.time() < blind_until: return self.answer(503, [], b"{}")
        way = None
        if self.command in ("POST", "DELETE") and CHANGES.search(path):
            with lock:
                if rnd.random() < share: way = rnd.choice(ways); done[way] += 1
                wait = rnd.random()
        if way == "refused": return self.answer(503, [], b'{"error":{"message":"busy","type":"ServiceUnavailableException","code":503}}')
        if way == "cut": return self.hang_up()
        if way == "late":
            threading.Thread(target=lambda: (time.sleep(wait), self.forward(body))).start()
            return self.hang_up()
        if way == "slow": time.sleep(0.5)
        if way == "blind": blind_until = time.time() + 0.5
        got = self.forward(body)
        if way in ("lost", "blind"): return self.hang_up()
        if way == "error": return self.answer(rnd.choice([500, 502, 504]), [], b"oops")
        self.answer(*got)

    do_GET = do_POST = do_DELETE = do_HEAD = go


class Server(ThreadingHTTPServer):
    daemon_threads, request_queue_size = True, 256

    def handle_error(self, *a): pass


Server(("127.0.0.1", port), Lossy).serve_forever()
