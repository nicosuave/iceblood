#!/usr/bin/env python3
"""DROP TABLE in a directory that is killed or stopped while it removes the files. What a killed one left must not keep DROP SCHEMA
from working, and goes with the next DROP TABLE or DROP SCHEMA beside it. What a live one is removing is left to it.

    python3 tests/writes/stopped_drops.py ICEBLOOD [ROUNDS]
"""
import fcntl, glob, os, signal, subprocess, sys, tempfile, time

ICE = sys.argv[1]
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 3
PARTITIONS = 2000


def start(root, sql):
    return subprocess.Popen([ICE, "--no-init", "--folder", root, sql], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def must(root, sql):
    p = start(root, sql)
    out = p.communicate(timeout=300)[0]
    assert p.returncode == 0, (sql, out)


def left(root):
    return glob.glob(f"{root}/s/.dropped-*")


def files(root):
    return sum(len(names) for _, _, names in os.walk(f"{root}/s"))


def is_locked(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def drop_until_moved(root, how):
    """Sends signal `how` to a DROP TABLE that has moved the table's directory away and not yet removed it."""
    must(root, f"create table s.t partitioned by (i) as select i::int as i from range({PARTITIONS}) r(i)")
    p = start(root, "drop table s.t")
    while p.poll() is None and not left(root):
        pass
    # It has the schema's lock for a moment longer, and stopped there it would keep everybody out.
    while p.poll() is None and is_locked(f"{root}/s"):
        pass
    if p.poll() is None:
        p.send_signal(how)
    time.sleep(0.05)
    assert left(root) and files(root), "DROP TABLE was too fast: give it more partitions"
    return p


for k in range(ROUNDS):
    with tempfile.TemporaryDirectory() as root:
        must(root, "create schema s")
        drop_until_moved(root, signal.SIGKILL).wait()
        must(root, "create table s.other as select 1 a")
        must(root, "drop schema s cascade")
        assert not os.path.exists(f"{root}/s")

        must(root, "create schema s")
        drop_until_moved(root, signal.SIGKILL).wait()
        must(root, "create table s.other as select 1 a")
        must(root, "drop table s.other")
        assert not left(root), left(root)

        # One that is only slow.
        live = drop_until_moved(root, signal.SIGSTOP)
        before = files(root)
        must(root, "create table s.other as select 1 a")
        must(root, "drop table s.other")
        assert files(root) == before, "DROP TABLE removed what another one was removing"
        waiting = start(root, "drop schema s")
        time.sleep(1)
        assert waiting.poll() is None and files(root) == before, "DROP SCHEMA didn't wait for a DROP TABLE"
        live.send_signal(signal.SIGCONT)
        for p in (live, waiting):
            out = p.communicate(timeout=300)[0]
            assert p.returncode == 0, out
        assert not os.path.exists(f"{root}/s")
print(f"{ROUNDS} rounds of killed and stopped DROP TABLE: nothing is left, and nothing was taken from a live one")
