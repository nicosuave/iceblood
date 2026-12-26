#!/usr/bin/env python3
"""Runs DuckDB's own sqllogictest files on iceblood. The sources are fetched once, at a pinned version, and aren't in this repository.

suite.py ICEBLOOD                   the files of passing.txt, which passed whole before or except for what is refused on purpose;
                                    fails if one doesn't any more
suite.py ICEBLOOD all [ARGS..]      all of test/sql, with a run on DuckDB as the control
suite.py ICEBLOOD PATH.. [ARGS..]   these files or directories, such as test/sql/window
"""

import hashlib
import os
import pathlib
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

VERSION = "2.0.1"
URL = f"https://codeload.github.com/duckdb/duckdb/tar.gz/refs/tags/v{VERSION}"
SHA256 = "1deae9d4917bd069c46c25c6ddbe51a2ef06cc7c12e6a10132af4fa0fb834a14"
HERE = pathlib.Path(__file__).resolve().parent
CACHE = pathlib.Path(os.environ.get("ICEBLOOD_LOGIC", pathlib.Path(tempfile.gettempdir()) / "iceblood-logic"))


def source():
    """The directory with DuckDB's sources."""
    root = CACHE / f"duckdb-{VERSION}"
    if root.is_dir():
        return root
    CACHE.mkdir(parents=True, exist_ok=True)
    print(f"fetching {URL}", file=sys.stderr)
    with tempfile.TemporaryDirectory(dir=CACHE) as place:
        archive = pathlib.Path(place) / "source.tar.gz"
        digest = hashlib.sha256()
        with urllib.request.urlopen(URL, timeout=60) as r, open(archive, "wb") as f:
            while part := r.read(1 << 20):
                digest.update(part)
                f.write(part)
        if digest.hexdigest() != SHA256:
            sys.exit(f"{URL} has the SHA-256 {digest.hexdigest()}, expected {SHA256}")
        with tarfile.open(archive) as t:
            t.extractall(place, filter="data")
        try:
            (pathlib.Path(place) / root.name).rename(root)
        except OSError:
            # Another script of tests/quick.sh was faster.
            if not root.is_dir():
                raise
    return root


def run(binary, places, root, *more):
    return subprocess.run([sys.executable, HERE / "run.py", binary, *places, "--root", root, *more]).returncode


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    binary, *rest = sys.argv[1:]
    root = source()
    if not rest:
        names = (HERE / "passing.txt").read_text().split()
        return run(binary, [root / n for n in names], root, "--show", "5")
    if rest[0] != "all":
        flags = next((i for i, a in enumerate(rest) if a.startswith("--")), len(rest))
        return run(binary, [root / p for p in rest[:flags]], root, *rest[flags:])
    control = CACHE / "control.jsonl"
    if not control.exists():
        print("running the files on DuckDB, for the control", file=sys.stderr)
        run("duckdb", [root / "test/sql"], root, "--out", control)
    return run(binary, [root / "test/sql"], root, "--control", control, *rest[1:])


if __name__ == "__main__":
    sys.exit(main())
