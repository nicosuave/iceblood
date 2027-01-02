#!/usr/bin/env python3
"""Differential checks for partial, bypassed and ordinary grouped exchanges."""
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
    # Both producers have overlapping keys. k=1 and id=1 each have only
    # NULL payloads. k and id exercise low and high state cardinalities.
    ddl = ["CREATE TABLE t (id BIGINT, k BIGINT, v BIGINT)"]
    for shift in (0, 1):
        ddl.append(f"""INSERT INTO t SELECT i, CASE WHEN i%53<>0 THEN i%53 END,
                       CASE WHEN i%53<>1 AND i%11<>0 THEN i*{shift+1}-12000 END
                       FROM range(30000) r(i)""")
    invoke(args.binary, env, ";".join(ddl), args.workers, folder=folder)
    table = snapshot(folder)
    with ExitStack() as stack:
        hosts = [stack.enter_context(server(args, dict(env, ICEBLOOD_TOKEN=token),
                                            extra=["--exchange-root", root])) for _ in range(2)]
        base = [args.binary, "--no-init", "--workers", str(args.workers), "--memory", "512",
                "--cache-memory", "128", "--stats", "--distributed", ",".join(url for url, _ in hosts),
                "--exchange-dir", root]

        def expect(name, key, items, expected):
            sql = f"SELECT {key}, {items} FROM {table} GROUP BY {key} ORDER BY 1"
            reference, _ = invoke(args.binary, env, sql, args.workers)
            for flags in ([], ["--adaptive-groups"], ["--adaptive-groups", "--worker-writes"],
                          ["--adaptive-groups", "--worker-writes", "--typed-fragments"]):
                run = subprocess.run([*base, *flags, sql], env=dict(env, ICEBLOOD_WORKER_TOKEN=token),
                                     text=True, capture_output=True, timeout=180)
                if run.returncode or not reference.stdout or run.stdout != reference.stdout or any(root.iterdir()):
                    raise RuntimeError(f"{name} {flags} failed, differed or leaked files\n{run.stderr}")
                traces = re.findall(r"^exchange adaptive groups: (\d+) original rows, (\d+) states, "
                                    r"(\d+) partial producers, (\d+) bypass producers$", run.stderr, re.M)
                got = [tuple(map(int, trace)) for trace in traces]
                want = [expected] if flags and expected else []
                if got != want or not re.search(r"^distributed exchange: .*\(group\)$", run.stderr, re.M):
                    raise RuntimeError(f"wrong path {name} {flags} expected {want}\n{run.stderr}")
            print("ok", name, len(reference.stdout.splitlines()) - 1, "output rows", *traces)

        items = "count(*), count(v), min(v), max(v)"
        expect("partial", "k", items, (60000, 106, 2, 0))
        expect("bypass", "id", items, (60000, 60000, 1, 1))
        expect("distinct fallback", "k", "count(DISTINCT v), count(*)", None)
        expect("filtered fallback", "k", "count(*) FILTER (WHERE v > 0), min(v)", None)
        print("engine PIDs", *(engines(pid) for _, pid in hosts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as directory:
        check(args, Path(directory).resolve())
