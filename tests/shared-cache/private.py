"""An engine keeps no copy of its own of the bytes that the server's engines share.

    S3SIM=./s3sim private.py ICEBLOOD

Reads each of twenty columns of 32 MB once, one query at a time, so that no decompressed page is kept, and prints the
private memory of the larger engine (RssAnon) as it goes. Fails if that is more than 300 MB at the end. Linux only.
"""
import os
import re
import subprocess
import sys

from crossing import BINARY, DATA, S3SIM, ask, free_port, mk, np, pa, pin

ROWS = 4_000_000
COLUMNS = [f"c{i}" for i in range(20)]
LIMIT = 300_000_000


def make_table():
    rng = np.random.default_rng(1)
    rows = pa.table({name: pa.array(rng.integers(0, 2**62, ROWS)) for name in COLUMNS})
    table = mk("private", rows)
    table.append(rows)
    pin(table)


def private(pid):
    """The most that a process below `pid` holds."""
    held = 0
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            status = open(f"/proc/{p}/status").read()
        except OSError:
            continue
        if int(re.search(r"PPid:\t(\d+)", status)[1]) == pid and "RssAnon" in status:
            held = max(held, int(re.search(r"RssAnon:\s+(\d+)", status)[1]) * 1024)
    return held


def main():
    make_table()
    store_port, port = free_port(), free_port()
    store = subprocess.Popen([S3SIM, "--port", str(store_port), "--latency-us", "1000", DATA])
    env = {**os.environ, "AWS_ENDPOINT_URL": f"http://127.0.0.1:{store_port}", "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "y", "AWS_REGION": "us-east-1"}
    server = subprocess.Popen([BINARY, "serve", "--listen", f"127.0.0.1:{port}", "--folder", "s3://wh", "--queries", "2", "--cache-memory", "1000"], env=env, stderr=subprocess.PIPE, text=True)
    try:
        if "listening" not in server.stderr.readline():
            sys.exit("the server didn't start")
        for name in COLUMNS:
            took = ask(port, f"SELECT sum({name} // 1000) FROM private")
            held = private(server.pid)
            print(f"{name}: {took:.2f} s, an engine holds {held / 1e6:.0f} MB")
    finally:
        server.terminate()
        store.terminate()
    if held > LIMIT:
        sys.exit(f"an engine holds {held / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
