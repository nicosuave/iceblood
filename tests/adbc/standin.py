"""A stand-in for `iceblood serve` that follows docs/protocol.md and misbehaves on request.

    python standin.py PORT [CERTIFICATE KEY]

SQL goes to DuckDB, except for:

    big N           N rows in batches of 65,536
    big N breaks    the same, also as from big N breaks, which the driver knows to be a query, but a stream ends in its middle and the query is reported as failed
    big N slow      the same, 0.3 s before each batch
    types           one column of every Arrow type that the driver can pass on
    types damaged N the same with random bytes changed, seeded by N
    hang            no answer until cancelled
    echo            the parameters themselves

STANDIN_TOKEN is the token it wants. STANDIN_OLD=1 makes it a server without parameters.
"""
import datetime
import decimal
import io
import json
import os
import random
import re
import ssl
import sys
import threading
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import duckdb
import pyarrow as pa
import pyarrow.ipc as ipc

warnings.filterwarnings("ignore", "Arrow output on a DB-API result")
ARROW = "application/vnd.apache.arrow.stream"
TOKEN = os.environ.get("STANDIN_TOKEN")
OLD = bool(os.environ.get("STANDIN_OLD"))
TABLES = {("sales",): ["orders", "items"], ("sales", "eu"): ["orders"]}
TABLE = pa.schema([("id", pa.int64()), ("amount", pa.decimal128(12, 2)), ("note", pa.string())])
queries = {}
big_tables = {}


def every_type():
    ints = pa.list_(pa.int32())
    D = decimal.Decimal
    return pa.table({
        "bool": pa.array([True, None, False]),
        "int8": pa.array([1, None, 3], pa.int8()),
        "uint64": pa.array([2**64 - 1, None, 0], pa.uint64()),
        "float": pa.array([1.5, None, 2], pa.float32()),
        "decimal": pa.array([D("1.25"), None, D("-3.50")], pa.decimal128(12, 2)),
        "date": pa.array([datetime.date(2020, 1, 1), None, datetime.date(1960, 1, 1)]),
        "timestamp": pa.array([0, None, 5], pa.timestamp("us")),
        "timestamptz": pa.array([0, None, 5], pa.timestamp("ns", "UTC")),
        "time32": pa.array([1, None, 2], pa.time32("ms")),
        "time64": pa.array([1, None, 2], pa.time64("ns")),
        "duration": pa.array([1, None, 2], pa.duration("s")),
        "text": pa.array(["x", None, "ünï"]),
        "large_text": pa.array(["x", None, "y"], pa.large_string()),
        "binary": pa.array([b"\0", None, b""]),
        "fixed": pa.array([b"ab", None, b"cd"], pa.binary(2)),
        "null": pa.nulls(3),
        "list": pa.array([[1, 2], None, []], ints),
        "lists": pa.array([[[1], None], None, []], pa.list_(ints)),
        "fixed_list": pa.array([[1, 2], None, [3, 4]], pa.list_(pa.int64(), 2)),
        "struct": pa.array([{"x": 1, "y": "q"}, None, {"x": None, "y": "r"}]),
        "dictionary": pa.array(["a", None, "b"]).dictionary_encode(),
    })


def big_table(n):
    if n not in big_tables:
        big_tables[n] = pa.table({
            "a": pa.array(range(n), pa.int64()),
            "s": pa.array([f"row {i % 1000}" for i in range(n)]),
            "d": pa.array([i * 0.5 for i in range(n)]),
        })
    return big_tables[n]


def run(sql, values):
    if sql.startswith(("big ", "from big ")):
        return big_table(int(sql.removeprefix("from ").split()[1]))
    if sql.startswith("types"):
        return every_type()
    if sql == "echo":
        return values
    bound = [column[0].as_py() for column in values.columns] if values is not None else None
    return duckdb.connect().execute(sql, bound).to_arrow_table()


def schema_of(sql, values):
    return TABLE if 'from "sales"' in sql else run(sql, values).schema


class Query:
    def __init__(self):
        self.stop = threading.Event()


class Body(io.RawIOBase):
    """Writes HTTP chunks, damaged ones if there is a `damage` generator."""

    def __init__(self, handler, damage):
        self.handler, self.damage = handler, damage

    def writable(self):
        return True

    def write(self, data):
        data = bytearray(data)
        if self.damage and data and self.damage.random() < 0.15:
            for _ in range(self.damage.choice([1, 1, 3])):
                data[self.damage.randrange(len(data))] = self.damage.choice([0, 1, 127, 128, 255, self.damage.randrange(256)])
        for i in range(0, len(data), 70_001):
            self.handler.chunk(bytes(data[i:i + 70_001]))
        return len(data)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    wbufsize = 1 << 20
    disable_nagle_algorithm = True

    def log_message(self, *_):
        pass

    def chunk(self, data):
        self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))

    def answer(self, status, body=b"", kind="application/json"):
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def json(self, value, status=200):
        self.answer(status, json.dumps(value).encode())

    def error(self, status, message, sqlstate):
        self.json({"error": {"message": message, "sqlstate": sqlstate}}, status)

    def allowed(self):
        if TOKEN and self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self.error(401, "bad token", "28000")
            return False
        return True

    def stream(self, q, k):
        self.send_response(200)
        self.send_header("Content-Type", ARROW)
        self.send_header("Transfer-Encoding", "chunked")
        if k == 0:
            self.send_header("Iceblood-Streams", str(q.streams))
            self.send_header("Iceblood-Rows", str(q.table.num_rows))
        self.end_headers()
        damage = random.Random(int(q.sql.split()[-1])) if "damaged" in q.sql else None
        writer = ipc.new_stream(Body(self, damage), q.table.schema, options=q.options)
        for i, batch in enumerate(q.batches[k::q.streams]):
            broken = q.sql.endswith("breaks") and i == 1 and k == q.streams - 1
            if q.sql.endswith("slow"):
                self.wfile.flush()
                broken = q.stop.wait(0.3)
            if broken:
                self.wfile.flush()
                self.close_connection = True
                return
            writer.write_batch(batch)
        writer.close()
        self.chunk(b"")
        self.wfile.flush()

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if not self.allowed():
            return
        values = None
        length = self.headers.get("Iceblood-Sql-Length")
        if length is not None:
            values = ipc.open_stream(body[int(length):]).read_all()
            values.validate(full=True)
            body = body[:int(length)]
        sql = body.decode()
        if self.path == "/v1/schema":
            try:
                schema = schema_of(sql, values)
            except duckdb.Error as e:
                return self.error(400, str(e), "42000")
            out = io.BytesIO()
            ipc.new_stream(out, schema).close()
            return self.answer(200, out.getvalue(), ARROW)
        q = queries[self.headers["Iceblood-Query-Id"]] = Query()
        q.sql = sql
        if sql == "hang":
            q.stop.wait(20)
            return self.error(499, "cancelled", "57014")
        try:
            q.table = run(sql, values)
        except duckdb.Error as e:
            return self.error(400, str(e), "42000")
        codec = re.search(r'codecs="(\w+)', self.headers.get("Accept", ""))
        q.options = ipc.IpcWriteOptions(compression=codec[1] if codec else None)
        q.batches = q.table.to_batches(max_chunksize=65_536)
        q.streams = min(int(self.headers.get("Iceblood-Max-Streams") or 1), max(1, len(q.batches)))
        self.stream(q, 0)

    def do_GET(self):
        if not self.allowed():
            return
        path, _, arguments = self.path.partition("?")
        value = tuple(arguments.partition("=")[2].split("%1F")) if arguments else ()
        if path == "/v1/server":
            return self.json({"name": "iceblood", "version": "0.1.0", "protocol": 1, "max_streams": 16, "parameters": not OLD})
        if path == "/v1/namespaces":
            return self.json({"namespaces": [n for n in TABLES if n[:-1] == value]})
        if path == "/v1/tables":
            return self.json({"tables": [[*value, t] for t in TABLES.get(value, [])]})
        if m := re.fullmatch(r"/v1/query/([^/]+)/(\d+)", path):
            return self.stream(queries[m[1]], int(m[2]))
        if m := re.fullmatch(r"/v1/query/([^/]+)", path):
            stopped = m[1] in queries and queries[m[1]].stop.is_set()
            error = ("cancelled", "57014") if stopped else ("storage fell over", "58030")
            return self.json({"id": m[1], "state": "failed", "error": {"message": error[0], "sqlstate": error[1]}})
        self.error(404, "no such address", "02000")

    def do_DELETE(self):
        if not self.allowed():
            return
        q = queries.get(self.path.rpartition("/")[2])
        if q:
            q.stop.set()
        self.answer(204)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def handle_error(self, *_):
        """Clients that hang up are part of the checks."""


if __name__ == "__main__":
    server = Server(("127.0.0.1", int(sys.argv[1])), Handler)
    if len(sys.argv) > 2:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(sys.argv[2], sys.argv[3])
        server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    server.serve_forever()
