"""Cancel a statement before BEGIN answers and while its POST is still unknown to the server."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from common import *


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def answer(self, status, value=None):
        body = json.dumps(value).encode() if value is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if status == 499:
            time.sleep(0.05)  # The driver has to wait for the body to learn why.
        if body:
            self.wfile.write(body)

    def do_GET(self):
        if self.path == "/v1/server":
            return self.answer(200, {"name": "iceblood", "version": "0.1.0", "protocol": 1,
                                     "transactions": True, "max_streams": 1})
        assert self.path == self.server.query
        self.server.probes += 1
        if self.server.probes == 1:
            return self.answer(404, {"error": {"message": "no query", "sqlstate": "02000"}})
        self.answer(200, {"state": "running"})

    def do_DELETE(self):
        # An early DELETE is a successful no-op, just like the real server.
        if self.server.probes >= 2 and self.path == self.server.query:
            self.server.stopped.set()
        self.answer(204)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/v1/transaction":
            self.server.started.set()
            self.server.resume.wait(10)
            return self.answer(200, {"id": "t", "idle_seconds": 60})
        if self.path == "/v1/transaction/rollback":
            return self.answer(200, {})
        assert self.path == "/v1/query"
        self.server.query = "/v1/query/" + self.headers["Iceblood-Query-Id"]
        self.server.started.set()
        if self.server.in_flight:
            self.server.stopped.wait(10)
        self.answer(499, {"error": {"message": "cancelled", "sqlstate": "57014"}})


def race(in_flight, connection):
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.started = threading.Event()
        server.resume = threading.Event()
        server.stopped = threading.Event()
        server.query = None
        server.probes = 0
        server.in_flight = in_flight
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            with dbapi.connect(driver=LIB, db_kwargs={"uri": url}, autocommit=in_flight) as conn, conn.cursor() as cur:
                errors = []

                def execute():
                    try:
                        cur.execute("insert into t values (1)")
                    except Exception as exc:
                        errors.append(str(exc))

                thread = threading.Thread(target=execute)
                thread.start()
                try:
                    assert server.started.wait(10), "the statement didn't reach the server"
                    if connection:
                        conn.adbc_connection.cancel()
                    else:
                        cur.adbc_cancel()
                finally:
                    server.resume.set()
                    thread.join(15)
                assert not thread.is_alive()
                assert len(errors) == 1 and "cancel" in errors[0].lower(), errors
                if in_flight:
                    assert server.stopped.is_set(), "the cancel overtook the POST"
                else:
                    assert server.query is None, "a statement cancelled during BEGIN was sent"
        finally:
            server.shutdown()


for in_flight in (False, True):
    for connection in (False, True):
        check(f"cancel during {'dispatch' if in_flight else 'BEGIN'}, connection={connection}",
              lambda: race(in_flight, connection))
finish()
