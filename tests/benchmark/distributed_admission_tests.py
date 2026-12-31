#!/usr/bin/env python3
"""Refuse a buffered inbox on the second worker, release both grants, and retry with a smaller limit.

    python3 tests/benchmark/distributed_admission_tests.py ./iceblood
"""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

from distributed import invoke, snapshot
from distributed_stream import MARKER, addresses, gateway, reap_engines, worker


def check(binary, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    ddl = ["CREATE TABLE t (k BIGINT, v BIGINT)"]
    ddl.extend(f"INSERT INTO t SELECT i%2000,i+{n} FROM range(20000) r(i)" for n in range(4))
    invoke(binary, env, ";".join(ddl), 4, folder=folder)
    sql = f"SELECT k,count(*),min(v),max(v) FROM {snapshot(folder)} GROUP BY k ORDER BY k"
    cmd = [binary, "--no-init", "--memory", "512", "--workers", "4", "--stats"]
    local = subprocess.run([*cmd, sql], env=env, capture_output=True, timeout=90, check=True)
    if len(local.stdout.splitlines()) != 2001:
        raise RuntimeError("unexpected reference rows")
    roots = [folder / name for name in ("left", "right", "coordinator")]
    for root in roots:
        root.mkdir(mode=0o700)
    events = []

    def observe(owner, path, body, headers):
        if path.endswith("/reserve"):
            events.append(("reserve", owner))
        elif "/buffer/" in path:
            events.append(("buffer", owner))
        elif path.endswith("/release"):
            events.append(("release", owner))
        elif "/begin/" in path or path == "/v1/query" and body.startswith(MARKER):
            events.append(("work", owner))
        return False

    with ExitStack() as stack:
        targets = addresses()
        urls = [stack.enter_context(gateway(addr, i, roots[i], cut=observe)) for i, addr in enumerate(targets)]
        for i, cpu in enumerate(sorted(os.sched_getaffinity(0))[:2]):
            # Half of worker one's variable pool is 64,500,000 bytes, below 64 MiB.
            stack.enter_context(worker(binary, host, cpu, targets[i], roots[i], urls, queries=2,
                                       total_memory=172 if i else None))
        flags = ["--distributed", ",".join(urls), "--exchange-dir", roots[2], "--worker-writes",
                 "--stream-shuffle", "--pipelined", "--native-batches", "--incremental-receivers"]
        for mb in (64, 1):
            events.clear()
            run = subprocess.run([*cmd, *flags, "--receiver-memory-mb", str(mb), sql],
                                 env=client, capture_output=True, timeout=90)
            log = run.stderr.decode(errors="replace")
            expected = [(action, i) for action in ("reserve", "buffer") for i in range(2)]
            if mb == 64:
                expected.extend([("release", 0), ("release", 1)])
            if (run.returncode or run.stdout != local.stdout or any(any(r.iterdir()) for r in roots)
                    or events[:len(expected)] != expected or len(events) <= len(expected)
                    or events[len(expected)][0] != "work"
                    or ("exchange receiver admission declined" in log) != (mb == 64)
                    or ("exchange memory: group," in log) != (mb == 1)):
                raise RuntimeError(f"admission mismatch with {mb} MiB: {events}\n{log}")
            print("ok", mb, "MiB", expected, "before dispatch, 2000 matching groups and cleanup")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args.binary.resolve(strict=True), Path(tmp).resolve())
