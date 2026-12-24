"""Results made to send a client outside their buffers, or to hand it text that isn't UTF-8. It has its own server, whose answers are whole but wrong.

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


def text(kind, offsets, data, missing=None):
    """One column of text with the given ends, whatever they cut."""
    wide = "q" if kind == pa.large_string() else "i"
    valid = None if missing is None else pa.py_buffer(bytes([~(1 << missing) & 255]))
    array = pa.Array.from_buffers(kind, len(offsets) - 1, [valid, pa.py_buffer(struct.pack(f"<{len(offsets)}{wide}", *offsets)), pa.py_buffer(data)])
    parts, end = messages(pa.record_batch([array], names=["words"]))
    return b"".join(parts) + end


def claims(size):
    """A compressed column that says it has `size` bytes."""
    out, column = io.BytesIO(), pa.record_batch([pa.array(range(5000), pa.int64())], names=["x"])
    with pa.ipc.new_stream(out, column.schema, options=pa.ipc.IpcWriteOptions(compression="zstd")) as writer:
        writer.write_batch(column)
    raw, whole = out.getvalue(), struct.pack("<q", 40_000)
    assert raw.count(whole) >= 1, "the column isn't compressed"
    at = raw.rindex(whole)
    return raw[:at] + struct.pack("<q", size) + raw[at + 8:]


WORD = "aé€z".encode()
TEXT = {
    "cut": ([0, 2, 7], WORD), "garbage": ([0, 1, 2], b"a\xff"), "cut at the end": ([0, 1, 2], WORD),
}

RESULTS = {
    **{f"{kind} {name}": text(kind, *x) for kind in (pa.string(), pa.large_string()) for name, x in TEXT.items()},
    "missing": text(pa.string(), [0, 1, 2, 3], b"a\xffb", 1), "bytes": text(pa.string(), [0, 1, 3, 6, 7], WORD),
    "huge": claims(1 << 39), "right": claims(40_000),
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
for kind in (pa.string(), pa.large_string()):
    for name in TEXT:
        refuse(f"{kind} that isn't UTF-8: {name}", lambda: query(conn, f"{kind} {name}"), '"words"', "UTF-8", "22021")


def equal(sql, want):
    got = query(conn, sql).column(0).to_pylist()
    assert got == want, got[:10]


check("text of characters of all lengths", lambda: equal("bytes", ["a", "é", "€", "z"]))
check("bytes under a missing value", lambda: equal("missing", ["a", None, "b"]))
check("a compressed column", lambda: equal("right", list(range(5000))))
refuse("a compressed column that claims 512 GiB", lambda: query(conn, "huge"), "out of range")
conn.close()
finish()
