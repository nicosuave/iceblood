"""CREATE INDEX over two remote files first reads one vector's length, a scan that any worker may end. It must end for all.

    S3SIM=./s3sim early.py ICEBLOOD [TABLES]

Fails if a statement takes longer than 10 s.
"""
import os
import pathlib
import socket
import subprocess
import sys

BINARY = os.path.abspath(sys.argv[1])
TABLES = int(sys.argv[2]) if len(sys.argv) > 2 else 24
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "nested"))

import numpy as np  # noqa: E402
import pyarrow as pa  # noqa: E402
from fx import DATA, S3SIM, mk, pin  # noqa: E402

ROWS, SIZE = 3000, 256


def make_table(name, rng):
    table = None
    for k in range(2):
        values = pa.array(rng.standard_normal(ROWS * SIZE).astype("f4"))
        vectors = pa.ListArray.from_arrays(pa.array(range(0, ROWS * SIZE + 1, SIZE), pa.int32()), values)
        rows = pa.table({"id": pa.array(range(k * ROWS, (k + 1) * ROWS), pa.int64()), "e": vectors})
        table = table or mk(name, rows)
        table.append(rows)
    pin(table)


def main():
    rng = np.random.default_rng(1)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    store = subprocess.Popen([S3SIM, "--port", str(port), "--latency-us", "20000", "--jitter-us", "60000", "--conn-mbps", "50", DATA])
    env = {**os.environ, "AWS_ENDPOINT_URL": f"http://127.0.0.1:{port}", "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "y", "AWS_REGION": "us-east-1"}
    hung = 0
    try:
        for k in range(TABLES):
            make_table(f"early{k}", rng)
            try:
                subprocess.run([BINARY, "--folder", "s3://wh", f"CREATE INDEX ON early{k} USING ivf (e) WITH (lists = 4)"], env=env, timeout=10, check=True, stdout=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                hung += 1
    finally:
        store.terminate()
        store.wait()
    print(f"{hung} of {TABLES} hung")
    if hung:
        sys.exit(1)


main()
