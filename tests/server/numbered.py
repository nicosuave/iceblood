"""A result with stored sequence numbers must wait for commit, even when it exceeds the Arrow queue.

    numbered.py ICEBLOOD
"""
import http.client
import socket
import subprocess
import sys
import tempfile
import time

import pyarrow as pa


def query(port, sql):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        c.request("POST", "/v1/query", sql)
        response = c.getresponse()
        assert response.status == 200, (sql, response.status, response.read()[:300])
        return pa.ipc.open_stream(response).read_all()
    finally:
        c.close()


with tempfile.TemporaryDirectory() as folder:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = subprocess.Popen([sys.argv[1], "serve", "--no-init", "--listen", f"127.0.0.1:{port}", "--folder", folder,
                               "--allow-writes", "--memory", "128", "--cache-memory", "16", "--workers", "2",
                               "--queries", "1", "--trials", "0", "--engine-memory", "0"])
    try:
        for _ in range(200):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    break
            except OSError:
                time.sleep(.05)
        else:
            raise AssertionError("server did not start")
        query(port, "create sequence ids")
        query(port, "create table many as select i from range(160000) r(i)")
        # The 25 MB result is larger than the 16 MB queue. Workers may deliver batches in either order.
        rows = query(port, "select nextval('ids')::varchar || repeat('q', 150) from many")
        assert rows.num_rows == 160_000 and rows.nbytes > 16 << 20
        numbers = sorted(int(s.as_py().removesuffix("q" * 150)) for s in rows.column(0))
        assert numbers == list(range(1, 160_001))
        assert query(port, "select nextval('ids')").column(0)[0].as_py() == 160_001
        print("all 160000 numbers returned once")
    finally:
        server.kill()
        server.wait()
