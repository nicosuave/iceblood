"""Memory and descriptors after many queries, errors and connections. Linux only."""
import gc
import os

import pyarrow as pa

from common import *

conn = connect()


def memory_mb():
    with open("/proc/self/statm") as f:
        return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1e6


def descriptors():
    return len(os.listdir("/proc/self/fd"))


def steady(name, f, times, slack_mb=15):
    def run():
        for _ in range(max(times // 4, 5)):
            f()
        gc.collect()
        before = memory_mb(), descriptors()
        for _ in range(times):
            f()
        gc.collect()
        after = memory_mb(), descriptors()
        text = f"{before[0]:.0f} to {after[0]:.0f} MB, {before[1]} to {after[1]} descriptors"
        assert after[0] < before[0] + slack_mb and after[1] <= before[1] + 2, text
        return text

    check(name, run)


def bad_query():
    try:
        query(conn, "nope")
    except Exception:
        return
    raise AssertionError("no error")


text = pa.table({"s": ["x" * 1_000_000]})
steady("small queries", lambda: query(conn, "select 1 as x"), 300)
steady("large results", lambda: query(conn, "big 1000000", compression="lz4"), 20)
steady("every type", lambda: query(conn, "types"), 200)
steady("errors", bad_query, 200)
steady("connections", lambda: connect().close(), 200)
steady("GetObjects", lambda: conn.adbc_get_objects(depth="all").read_all(), 50)
steady("a parameter of 1 MB", lambda: query(conn, "select length(?) as n", text), 60)
conn.close()
finish()
