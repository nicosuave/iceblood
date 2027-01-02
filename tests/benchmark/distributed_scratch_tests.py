#!/usr/bin/env python3
"""Lose a scratch grant after both fronts take it, then run the same query again.

    python3 tests/benchmark/distributed_scratch_tests.py ./iceblood
"""
import argparse
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

from distributed import invoke, snapshot
from distributed_receiver_tests import await_drain, workers
from distributed_stream import MARKER, reap_engines


def check(binary, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    ddl = ["CREATE TABLE t (k BIGINT, v BIGINT)"]
    ddl.extend(f"INSERT INTO t SELECT i%2000,i+{n} FROM range(20000) r(i)" for n in range(4))
    invoke(binary, env, ";".join(ddl), 4, folder=folder)
    sql = f"SELECT k,count(*),min(v),max(v) FROM {snapshot(folder)} GROUP BY k ORDER BY k"
    cmd = [binary, "--no-init", "--memory", "512", "--workers", "4"]
    local = subprocess.run([*cmd, sql], env=env, capture_output=True, timeout=90, check=True)
    roots = [folder / name for name in ("left", "right", "coordinator")]
    for root in roots:
        root.mkdir(mode=0o700)
    events = []

    def observe(owner, path, body, headers):
        # The gateway calls this only after the real worker returned 200.
        if path.endswith("/scratch/67108864"):
            events.append(("grant", owner))
            return lose and owner == 1
        if path.endswith("/close"):
            events.append(("close", owner))
        elif path.endswith("/reserve") or "/begin/" in path or (path == "/v1/query" and body.startswith(MARKER)):
            events.append(("dispatch", owner))
        return False

    with workers(binary, dict(env, ICEBLOOD_TOKEN=token), roots, 2, observe) as flags:
        for lose in (True, False):
            events.clear()
            run = subprocess.run([*cmd, *flags, "--exchange-mb", "64", sql],
                                 env=dict(env, ICEBLOOD_WORKER_TOKEN=token), capture_output=True, timeout=90)
            await_drain(roots[:2])
            if (sorted(events[:2]) != [("grant", 0), ("grant", 1)]
                    or sorted(events[-2:]) != [("close", 0), ("close", 1)]
                    or any(kind != "dispatch" for kind, _ in events[2:-2])
                    or (len(events) == 4) != lose or (run.returncode != 0) != lose
                    or run.stdout != (b"" if lose else local.stdout) or any(any(root.iterdir()) for root in roots)):
                raise RuntimeError(f"lost grant={lose}, status={run.returncode}, events={events}\n{run.stderr!r}")
            print("ok", "lost grant, no dispatch" if lose else "both grants, exact groups", "and both roots closed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args.binary.resolve(strict=True), Path(tmp).resolve())
