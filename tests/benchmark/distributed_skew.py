#!/usr/bin/env python3
"""Check adaptive shared-storage join splits against ordinary exchanges and local SQL."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from distributed import engines, invoke, reap_engines, server, snapshot


def check(args, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    root = folder / "shared"
    root.mkdir(mode=0o700)

    def make(name, inserts):
        path = folder / name
        path.mkdir()
        ddl = ["CREATE TABLE t (id BIGINT, k BIGINT)"] + [f"INSERT INTO t {sql}" for sql in inserts]
        invoke(args.binary, env, ";".join(ddl), args.workers, folder=path)
        return snapshot(path)

    # The same hot key reaches one logical owner from both producers. Keep
    # a cold tail, NULL keys, duplicate build rows and unmatched rows on both sides.
    left = make("left", [f"""SELECT i, CASE WHEN i%53=0 THEN NULL WHEN i%17=0 THEN i ELSE 7 END
                              FROM range({a}, {a+50000}) r(i)""" for a in (0, 50000)])
    right = make("right", ["VALUES (1, 7), (1, 7), (2, 7), (3, NULL), (4, -1), (5, 17)"])
    with ExitStack() as stack:
        hosts = [stack.enter_context(server(args, dict(env, ICEBLOOD_TOKEN=token),
                                            extra=["--exchange-root", root])) for _ in range(2)]
        base = [args.binary, "--no-init", "--workers", str(args.workers), "--memory", "512",
                "--cache-memory", "128", "--stats", "--distributed", ",".join(url for url, _ in hosts),
                "--exchange-dir", root]

        def expect(name, sql, split):
            reference, _ = invoke(args.binary, env, sql, args.workers)
            for flags in ([], ["--skew-joins"], ["--worker-writes", "--skew-joins"]):
                run = subprocess.run([*base, *flags, sql], env=dict(env, ICEBLOOD_WORKER_TOKEN=token),
                                     text=True, capture_output=True, timeout=180)
                if run.returncode or not reference.stdout or run.stdout != reference.stdout or any(root.iterdir()):
                    raise RuntimeError(f"{name} {flags} failed, differed or leaked files\n{run.stderr}")
                traces = re.findall(r"^exchange skew: owner (\d+), (\d+) probe rows, (\d+) slices, "
                                    r"(\d+) peak probe rows, (\d+) extra build bytes charged$", run.stderr, re.M)
                wanted = split and "--skew-joins" in flags
                if len(traces) != int(wanted) or not re.search(r"^distributed exchange: .*\(join\)$", run.stderr, re.M):
                    raise RuntimeError(f"wrong path {name} {flags}\n{run.stderr}")
                if wanted:
                    _, rows, slices, peak, charge = map(int, traces[0])
                    if slices != 2 or rows < 90000 or peak * 8 > rows * 7 or charge <= 0:
                        raise RuntimeError(f"bad split {name} {flags}\n{run.stderr}")
            print("ok", name, len(reference.stdout.splitlines()) - 1, "output rows", *traces)

        for kind in ("LEFT", "INNER", "SEMI", "ANTI", "FULL"):
            cols = "l.id" if kind in ("SEMI", "ANTI") else "l.id,r.id"
            expect(kind, f"""SELECT {cols} FROM {left} l {kind} JOIN {right} r
                           ON l.k=r.k AND l.id>r.id ORDER BY {cols}""", kind != "FULL")
        expect("null-safe", f"""SELECT l.id,r.id FROM {left} l LEFT JOIN {right} r
                              ON l.k IS NOT DISTINCT FROM r.k ORDER BY l.id,r.id""", True)
        expect("small", f"""SELECT l.id,r.id FROM {left} l LEFT JOIN {right} r
                          ON l.k=r.k WHERE l.id<10000 ORDER BY l.id,r.id""", False)
        print("engine PIDs", *(engines(pid) for _, pid in hosts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as directory:
        check(args, Path(directory).resolve())
