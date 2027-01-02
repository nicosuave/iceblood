"""Read results through ADBC. Pass a running iceblood server URL to check its output too."""
import io
import sys
import threading
from contextlib import closing
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pyarrow as pa

from common import check, connect, finish, query, refuse

MONEY = pa.decimal128(38, 9)
BIG = Decimal("12345678901234567890123456789.123456789")
SCHEMA = pa.schema([pa.field("amount", MONEY, metadata={"unit": "USD"})], metadata={"source": "sales"})


def ipc(*batches, schema=SCHEMA):
    out = io.BytesIO()
    with pa.ipc.new_stream(out, schema) as writer:
        for values in batches:
            col = values if isinstance(values, pa.Array) else pa.array(values, schema[0].type)
            writer.write_batch(pa.record_batch([col], schema=schema))
    return out.getvalue()


def overflow(value, valid=True):
    # A decimal's unscaled integer can fit 128 bits but exceed its declared precision.
    data = pa.py_buffer(value.to_bytes(16, "little", signed=True))
    bitmap = None if valid else pa.py_buffer(b"\x00")
    return ipc(pa.Array.from_buffers(MONEY, 1, [bitmap, data]))


def added_column():
    batch = pa.record_batch([pa.array([BIG], MONEY), pa.array([42])], names=["amount", "extra"])
    return ipc()[:-8] + batch.serialize().to_pybytes() + ipc()[-8:]


COUNT = pa.schema([("Count", pa.int64())])
FIRST = ipc([BIG])
CASES = {
    "empty": (0, [ipc()]),
    "complete": (4, [ipc([BIG, None], [Decimal("0")]), ipc([BIG.copy_negate()])]),
    "unknown": (None, [ipc([], [BIG])]),
    "null": (1, [overflow(-(1 << 127), valid=False)]),
    "too large": (1, [overflow(10**38)]),
    "too negative": (1, [overflow(-(10**38))]),
    "missing": (2, [FIRST]),
    "extra": (0, [FIRST]),
    "short peer": (2, [FIRST, ipc()]),
    "extra peer": (None, [ipc(), FIRST]),
    "cut peer": (None, [FIRST, None]),
    "extra column": (1, [added_column()]),
    "changed": (None, [FIRST[:-8] + ipc([Decimal("1.00")], schema=pa.schema([("amount", pa.decimal128(12, 2))]))]),
    "insert into t values (1)": (1, [ipc([], [7], schema=COUNT)]),
    "insert into t values (2)": (1, [ipc(schema=COUNT)]),
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def answer(self, data, kind="application/json", **headers):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        for name, value in headers.items():
            self.send_header(name, str(value))
        self.end_headers()
        self.wfile.write(data)

    def cut(self, qid):
        # Close after the consumer receives this batch, before the IPC end marker.
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.apache.arrow.stream")
        self.send_header("Iceblood-Query-Id", qid)
        self.send_header("Content-Length", str(len(FIRST)))
        self.end_headers()
        self.wfile.write(FIRST[:-8])
        self.wfile.flush()
        self.server.read_first.wait(10)
        self.close_connection = True

    def do_POST(self):
        sql = self.rfile.read(int(self.headers["Content-Length"])).decode()
        qid = self.headers["Iceblood-Query-Id"]
        if sql == "cut":
            return self.cut(qid)
        count, streams = CASES[sql]
        headers = {"Iceblood-Query-Id": qid, "Iceblood-Streams": len(streams)}
        if count is not None:
            headers["Iceblood-Rows"] = count
        if len(streams) > 1:
            self.server.peers[f"/v1/query/{qid}/1"] = streams[1]
        self.answer(streams[0], "application/vnd.apache.arrow.stream", **headers)

    def do_GET(self):
        if self.path == "/v1/server":
            self.answer(b'{"name":"iceblood","version":"0","protocol":1,"max_streams":2,"parameters":true}')
        elif self.path in self.server.peers:
            data = self.server.peers.pop(self.path)
            if data is None:
                return self.cut(self.path.split("/")[-2])
            self.answer(data, "application/vnd.apache.arrow.stream")
        else:
            self.answer(b'{"state":"failed","error":{"message":"worker interrupted","sqlstate":"58030"}}')

    def do_DELETE(self):
        self.answer(b"{}")


def complete(conn):
    expected = [BIG, None, BIG.copy_negate(), Decimal("0")]
    with conn.cursor() as cur:
        cur.execute("complete")
        with closing(cur.fetch_record_batch()) as reader:
            assert reader.schema.equals(SCHEMA, check_metadata=True), reader.schema
            batches = list(reader)
            assert len(batches) == 3
            assert all(b.schema.equals(SCHEMA, check_metadata=True) for b in batches)
    assert [v for b in batches for v in b.column(0).to_pylist()] == expected


def interrupted(conn, server, sql):
    server.read_first.clear()
    with conn.cursor() as cur:
        cur.execute(sql)
        with closing(cur.fetch_record_batch()) as reader:
            try:
                first = reader.read_next_batch()
                if sql == "cut peer":
                    assert reader.read_next_batch().column(0).to_pylist() == [BIG]
            finally:
                server.read_first.set()
            assert first.column(0).to_pylist() == [BIG]
            refuse(f"{sql} never returns EOF", reader.read_next_batch, "worker interrupted")
    assert first.column(0).to_pylist() == [BIG]


def write(conn, sql):
    with conn.cursor() as cur:
        cur.adbc_statement.set_sql_query(sql)
        return cur.adbc_statement.execute_update()


def wire():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.peers = {}
        server.read_first = threading.Event()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with connect(f"http://127.0.0.1:{server.server_port}") as conn:
                empty = query(conn, "empty")
                assert empty.num_rows == 0 and empty.schema.equals(SCHEMA, check_metadata=True)
                assert query(conn, "unknown").column(0).to_pylist() == [BIG]
                assert query(conn, "null").column(0).to_pylist() == [None]
                complete(conn)
                for sql in ("too large", "too negative"):
                    refuse(sql, lambda: query(conn, sql), "precision", "22003")
                for sql in ("missing", "short peer"):
                    refuse(sql, lambda: query(conn, sql), "declared row count", "08P01")
                refuse("extra", lambda: query(conn, "extra"), "advertised 0 rows", "08P01")
                refuse("an undeclared column", lambda: query(conn, "extra column"), "schema")
                refuse("a replacement schema", lambda: query(conn, "changed"), "schema")
                refuse("a short discarded result", lambda: write(conn, "missing"), "declared row count", "08P01")
                assert write(conn, "insert into t values (1)") == 7
                refuse("absent affected row count", lambda: write(conn, "insert into t values (2)"), "declared row count", "08P01")
                refuse("a batch on a peer after EOF", lambda: query(conn, "extra peer"), "missing a batch", "08P01")
                interrupted(conn, server, "cut")
                interrupted(conn, server, "cut peer")
                complete(conn)
        finally:
            server.read_first.set()
            server.shutdown()


def served(url):
    with connect(url) as conn:
        sql = f"""select case when i = 65536 then '{BIG}'::decimal(38,9)
                   else null::decimal(38,9) end as amount from range(65537) t(i) order by i"""
        with conn.cursor() as cur:
            cur.execute(sql)
            with closing(cur.fetch_record_batch()) as reader:
                assert reader.schema.names == ["amount"] and reader.schema[0].type == MONEY
                batches = list(reader)
                assert len(batches) >= 2 and all(b.schema == reader.schema for b in batches)
        got = pa.Table.from_batches(batches)
        got.validate(full=True)
        assert got.num_rows == 65537 and got.column(0).null_count == 65536
        assert got.column(0)[-1].as_py() == BIG
        empty = query(conn, sql + " limit 0")
        assert empty.num_rows == 0 and empty.schema == got.schema


if __name__ == "__main__":
    check("ADBC remote result lifecycle", wire)
    if len(sys.argv) > 1:
        check("decimal precision and schema across server batches and empty results", lambda: served(sys.argv[1]))
    finish()
