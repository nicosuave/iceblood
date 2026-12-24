"""Two engines of a server that each filter on the column the other one delivers must not wait for each other.

    S3SIM=./s3sim crossing.py ICEBLOOD [PAIRS]

Fails if a query takes longer than 2 s. An engine that waits in vain gives up after 3 s.
"""
import os
import pathlib
import socket
import subprocess
import sys
import threading
import time
import urllib.request

BINARY = os.path.abspath(sys.argv[1])
PAIRS = int(sys.argv[2]) if len(sys.argv) > 2 else 8
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "nested"))

import numpy as np  # noqa: E402
import pyarrow as pa  # noqa: E402
from fx import DATA, S3SIM, mk, pin  # noqa: E402

ROWS = 2_000_000
QUERIES = ["SELECT sum(b) FROM crossing WHERE a < 100000", "SELECT sum(a) FROM crossing WHERE b < 100000"]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_table():
    rng = np.random.default_rng(1)
    table = None
    for _ in range(2):
        rows = pa.table({name: pa.array(rng.integers(0, 10**9, ROWS)) for name in ("a", "b")})
        table = table or mk("crossing", rows)
        table.append(rows)
    pin(table)


def ask(port, sql):
    start = time.time()
    with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/v1/query", data=sql.encode()), timeout=60) as r:
        r.read()
    return time.time() - start


def together(port, queries):
    took = [None] * len(queries)

    def run(i):
        took[i] = ask(port, queries[i])

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(queries))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if None in took:
        sys.exit("a query failed")
    return took


def main():
    make_table()
    store_port = free_port()
    store = subprocess.Popen([S3SIM, "--port", str(store_port), "--latency-us", "20000", "--jitter-us", "60000", "--conn-mbps", "50", DATA])
    env = {**os.environ, "AWS_ENDPOINT_URL": f"http://127.0.0.1:{store_port}", "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "y", "AWS_REGION": "us-east-1"}
    worst = 0
    try:
        for _ in range(PAIRS):
            # A new server has nothing in memory.
            port = free_port()
            server = subprocess.Popen([BINARY, "serve", "--listen", f"127.0.0.1:{port}", "--folder", "s3://wh", "--queries", "2"], env=env, stderr=subprocess.PIPE, text=True)
            try:
                if "listening" not in server.stderr.readline():
                    sys.exit("the server didn't start")
                together(port, ["SELECT count(*) FROM crossing"] * 2)
                worst = max(worst, *together(port, QUERIES))
            finally:
                server.terminate()
                server.wait()
    finally:
        store.terminate()
        store.wait()
    print(f"{PAIRS} pairs, slowest query {worst:.2f} s")
    if worst > 2:
        sys.exit("a query waited for the other engine")


if __name__ == "__main__":
    main()
