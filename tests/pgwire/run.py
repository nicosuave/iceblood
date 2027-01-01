#!/usr/bin/env python3
"""Run all PostgreSQL wire protocol contract suites against an iceblood binary.

Usage: python3 tests/pgwire/run.py ICEBLOOD_BINARY [suite ...]
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SUITES = ["extended", "multistatement", "codecs", "copy", "faults", "sessions", "outcomes"]


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: python3 tests/pgwire/run.py ICEBLOOD_BINARY [suite ...]")
    binary = os.path.abspath(sys.argv[1])
    suites = sys.argv[2:] or DEFAULT_SUITES
    failed = []
    for name in suites:
        print(f"== pgwire/{name}", flush=True)
        path = os.path.join(HERE, f"{name}.py")
        res = subprocess.run([sys.executable, path, binary], timeout=180)
        if res.returncode != 0:
            failed.append(name)
    if failed:
        print("FAILED: " + ", ".join(failed))
        sys.exit(1)
    print(f"all {len(suites)} pgwire suites passed")


if __name__ == "__main__":
    main()
