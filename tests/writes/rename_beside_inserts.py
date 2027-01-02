#!/usr/bin/env python3
"""Create, rename, replace and drop tables while others in the same schema are written and maintained.

    python3 tests/writes/rename_beside_inserts.py ./iceblood [--seconds 10]

Every process is its own engine on one local folder. None of the statements may fail.
"""
import argparse
from collections import Counter
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--seconds", type=float, default=10)
    args = parser.parse_args()
    binary = str(Path(args.binary).resolve(strict=True))
    with tempfile.TemporaryDirectory() as folder:
        done, failed, stop = Counter(), [], threading.Event()

        def run(what, sql):
            p = subprocess.run([binary, "--no-init", "--workers", "1", "--folder", folder, sql],
                               capture_output=True, text=True, timeout=60)
            done[what] += 1
            if p.returncode:
                failed.append((what, p.stderr.strip()[:200]))

        run("setup", "create schema s; create table s.b(x int)")

        def insert():
            while not stop.is_set():
                run("insert", "insert into s.b select * from range(20000)")

        threads = [threading.Thread(target=insert) for _ in range(2)]
        for t in threads:
            t.start()
        end, i = time.time() + args.seconds, 0
        while time.time() < end:
            i += 1
            run("create", f"create table s.n{i}(x int)")
            run("insert one", f"insert into s.n{i} values (1)")
            run("rename", f"alter table s.n{i} rename to m{i}")
            run("replace", f"create or replace table s.m{i} as select 2 x")
            run("drop", f"drop table s.m{i}")
        stop.set()
        for t in threads:
            t.join()
        print(dict(done))
        for (what, why), n in Counter(failed).items():
            print(f"{n} of {done[what]} failed: {what}: {why}")
        sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
