"""Runs queries side by side on one server and compares each answer with one from a server that runs a query at a
time. Then checks that the memory its engines share goes away: with the server, with its engines when the server is
killed, and with the next server when all were killed.

    streams.py ICEBLOOD WAREHOUSE DIRECTORY_OF_SQL_FILES [STREAMS]

Needs pyarrow. The warehouse must be remote, since local files are not cached, and Linux is the only system with this.
"""
import glob
import math
import os
import random
import signal
import subprocess
import sys
import threading
import time
import urllib.request

import pyarrow.ipc

URL = "http://127.0.0.1:8129"


def shared():
    return set(glob.glob("/dev/shm/iceblood-cache-*"))


def start(binary, warehouse, queries):
    p = subprocess.Popen([binary, "serve", "--listen", "127.0.0.1:8129", "--warehouse", warehouse, "--queries", str(queries)],
                         stderr=subprocess.PIPE, text=True, start_new_session=True)
    line = p.stderr.readline()
    if "listening" not in line:
        sys.exit(line + p.stderr.read())
    return p


def ask(sql):
    with urllib.request.urlopen(urllib.request.Request(URL + "/v1/query", data=sql.encode()), timeout=600) as r:
        return pyarrow.ipc.open_stream(r).read_all().to_pylist()


def same(a, b):
    """The last digits of a sum of doubles depend on which thread added what."""
    def close(x, y):
        return x == y or (isinstance(x, float) and isinstance(y, float) and math.isclose(x, y, rel_tol=1e-12))
    return len(a) == len(b) and all(all(close(x, y) for x, y in zip(r.values(), s.values())) for r, s in zip(a, b))


def gone(what, before):
    for _ in range(50):
        if not shared() - before:
            print(f"shared memory is gone after {what}")
            return
        time.sleep(0.1)
    sys.exit(f"left after {what}: {shared() - before}")


def main():
    binary, warehouse, folder, *more = sys.argv[1:]
    streams = int(more[0]) if more else 4
    queries = {os.path.basename(f): open(f).read() for f in sorted(glob.glob(folder + "/*.sql"))}
    before = shared()

    p = start(binary, warehouse, 1)
    want = {n: ask(q) for n, q in queries.items()}
    os.kill(p.pid, signal.SIGTERM)
    p.wait()
    gone("the server ended", before)

    p = start(binary, warehouse, streams)
    wrong = []

    def stream(k):
        order = list(queries)
        random.Random(k).shuffle(order)
        for n in order:
            try:
                if not same(want[n], ask(queries[n])):
                    wrong.append(n)
            except OSError as e:
                wrong.append(f"{n}: {e}")

    threads = [threading.Thread(target=stream, args=(k,)) for k in range(streams)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    print(f"{streams} streams of {len(queries)} queries, {len(wrong)} wrong {sorted(wrong)}")
    os.kill(p.pid, signal.SIGKILL)
    p.wait()
    gone("the server was killed", before)

    p = start(binary, warehouse, 1)
    engines = subprocess.run(["pgrep", "-P", str(p.pid)], capture_output=True, text=True).stdout.split()
    for pid in [*engines, str(p.pid)]:
        os.kill(int(pid), signal.SIGSTOP)
    for pid in [*engines, str(p.pid)]:
        os.kill(int(pid), signal.SIGKILL)
    p.wait()
    if not shared() - before:
        sys.exit("nothing was left to clear, so that was not tested")
    p = start(binary, warehouse, 1)
    if len(shared() - before) != 1:
        sys.exit(f"the next server cleared nothing: {shared() - before}")
    print("the next server cleared what killed ones had left")
    os.kill(p.pid, signal.SIGTERM)
    p.wait()
    gone("that server ended", before)
    sys.exit(bool(wrong))


if __name__ == "__main__":
    main()
