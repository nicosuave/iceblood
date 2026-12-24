"""Results made to send a client outside their buffers. It has its own server, whose answers are whole but wrong.

The C data interface has no lengths, so what the driver lets through here, a client reads from its own memory.
"""
import io
import struct
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pyarrow as pa

from common import *


def messages(batch):
    """The batch as an Arrow stream, cut into messages."""
    out = io.BytesIO()
    with pa.ipc.new_stream(out, batch.schema) as writer:
        writer.write_batch(batch)
    raw, parts, at = out.getvalue(), [], 0
    while struct.unpack_from("<I", raw, at + 4)[0]:
        size = 8 + struct.unpack_from("<I", raw, at + 4)[0] + (pa.ipc.read_message(raw[at:]).body or b"").__len__()
        parts.append(raw[at:at + size])
        at += size
    return parts, raw[at:]


def words(keys, values, kind=pa.string()):
    return pa.DictionaryArray.from_arrays(pa.array(keys, pa.int32()), pa.array(values, kind), safe=False)


def keys(*which):
    parts, end = messages(pa.record_batch([words(which, ["aa", "bb"])], names=["x"]))
    return b"".join(parts) + end


def shared_dictionary():
    """Two columns of different types that claim the same dictionary, whose text holds offsets for the second."""
    texts = ["ABCD"] * 14 + ["ABCDEFGH"]
    (schema, first, _, batch), end = messages(pa.record_batch([words(range(15), texts), words(range(15), texts, pa.large_string())], names=["a", "b"]))
    one = struct.pack("<q", 1)
    assert schema.count(one) == 1, "the second column's id isn't where it was"
    offsets = struct.pack("<16i", *range(0, 60, 4), 64)
    first = first.replace(offsets, bytes(64)).replace("".join(texts).encode(), struct.pack("<8q", 0, *[3000] * 7))
    return schema.replace(one, bytes(8)) + first + batch + end


RESULTS = {
    "sound": keys(0, 1, None), "far": keys(0, 50_000_000), "next": keys(0, 2), "negative": keys(0, -1), "shared": shared_dictionary(),
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def answer(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.answer(b'{"name":"iceblood","version":"0","protocol":1,"max_streams":1,"parameters":true}', "application/json")

    do_DELETE = do_GET

    def do_POST(self):
        self.answer(RESULTS[self.rfile.read(int(self.headers["Content-Length"])).decode()], "application/vnd.apache.arrow.stream")


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
conn = connect(f"http://127.0.0.1:{server.server_port}")


def sound():
    assert query(conn, "sound").to_pylist() == [{"x": "aa"}, {"x": "bb"}, {"x": None}]


check("a sound dictionary", sound)
for name in ("far", "next", "negative"):
    refuse(f"a key outside its dictionary: {name}", lambda: query(conn, name), "outside its dictionary")
refuse("one dictionary under two types", lambda: query(conn, "shared"), "share a dictionary")
check("a sound dictionary after those", sound)
conn.close()
finish()
