"""Lost responses: commits whose outcome the server forgets, and statements on pooled connections. It has its own server, which drops connections."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pyarrow as pa

from common import *

drops = commits = rollbacks = 0
# What commits and rollbacks are answered with, before the usual answers.
ends = []
runs = []
ROWS = pa.record_batch([pa.array([1])], names=["n"])


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def answer(self, status, body, kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Iceblood-Query-Id", self.headers.get("Iceblood-Query-Id", "q"))
        self.send_header("Iceblood-Streams", "1")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.answer(200, json.dumps({"name": "iceblood", "version": "0.1.0", "protocol": 1, "max_streams": 1, "parameters": True, "transactions": True}).encode())

    def do_DELETE(self):
        self.answer(204, b"")

    def do_POST(self):
        global drops, commits, rollbacks
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        if self.path == "/v1/transaction":
            return self.answer(200, b'{"id":"abc","idle_seconds":60}')
        if self.path == "/v1/transaction/commit":
            commits += 1
            if drops:
                drops -= 1
                self.close_connection = True
                return None
            if ends:
                return self.answer(*ends.pop(0))
            return self.answer(404, b'{"error":{"message":"no such transaction","sqlstate":"25P01"}}')
        if self.path == "/v1/transaction/rollback":
            rollbacks += 1
            if ends:
                return self.answer(*ends.pop(0))
            return self.answer(200, b"{}")
        runs.append(body)
        if drops:
            drops -= 1
            self.close_connection = True
            return None
        out = pa.BufferOutputStream()
        with pa.ipc.new_stream(out, ROWS.schema) as writer:
            writer.write_batch(ROWS)
        self.answer(200, out.getvalue().to_pybytes(), "application/vnd.apache.arrow.stream")


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
conn = dbapi.connect(driver=LIB, db_kwargs={"uri": f"http://127.0.0.1:{server.server_port}"})
# The driver repeats a request once by itself if a pooled connection turns out closed, and the commit after that.
for lost, state in ((0, "25P01"), (1, "08007"), (2, "08007")):
    query(conn, "insert into t values (1)")
    drops, commits = lost, 0
    refuse(f"{lost} responses lost, outcome forgotten", conn.commit, state)
    check(f"{lost + 1} commit requests", lambda: commits == lost + 1 or [][0])
conn.rollback()
RUNNING = (503, b'{"error":{"message":"the commit is still running","sqlstate":"55006"}}')
COMMITTED = (409, b'{"error":{"message":"transaction already committed","sqlstate":"25P01"}}')
query(conn, "insert into t values (1)")
ends[:] = [RUNNING] * 3
refuse("commit still in progress", conn.commit, "08007")
refuse("a second commit whose outcome is forgotten", conn.commit, "08007")
query(conn, "insert into t values (1)")
ends[:] = [RUNNING] * 3 + [COMMITTED]
refuse("commit still in progress", conn.commit, "08007")
refuse("a rollback after the commit was made", conn.rollback, "25P01")
# Answers that say nothing about an earlier request.
for status, state in ((401, "28000"), (403, "42501"), (429, "53300"), (409, "55006")):
    refusal = (status, json.dumps({"error": {"message": "refused", "sqlstate": state}}).encode())
    query(conn, "insert into t values (1)")
    ends[:] = [refusal]
    refuse(f"a commit refused with {status}", conn.commit, state)
    conn.rollback()
    query(conn, "insert into t values (1)")
    drops, ends[:] = 2, [refusal]
    refuse(f"a commit refused with {status} after its response was lost", conn.commit, "08007")
    conn.rollback()
query(conn, "insert into t values (1)")
drops, commits, rollbacks = 1, 0, 0
refuse("an INSERT whose response is lost", lambda: query(conn, "insert into t values (2)"), "was lost")
refuse("commit after it", conn.commit, "25P02")
check("a rollback was sent, and no commit", lambda: (commits, rollbacks) == (0, 1) or [][0])
query(conn, "insert into t values (1)")
drops, commits, ends[:] = 2, 0, [(200, b"{}")]
refuse("a SELECT whose response is lost twice", lambda: query(conn, "select 1"), "was lost")
check("commit after it", conn.commit)
check("a commit was sent", lambda: commits == 1 or [][0])
conn.adbc_connection.set_autocommit(True)
# The first statement leaves a connection in the pool.
for sql, times in (("select 1", 2), ("insert into t values (1)", 1), ("with a as (select 1) insert into t from a", 1)):
    query(conn, "select 0")
    drops = 1
    runs.clear()
    if times == 2:
        check(f"retried: {sql}", lambda: query(conn, sql))
    else:
        refuse(f"not retried: {sql}", lambda: query(conn, sql), "08007", "was lost")
    check(f"received {times} times", lambda: runs == [sql] * times or [][0])
conn.close()
server.shutdown()
finish()
