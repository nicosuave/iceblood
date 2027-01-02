#!/usr/bin/env python3
"""Verify retained partitions, retries and changed-key controls on two Linux workers."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from distributed_chain_tests import fixture
from distributed_stream import MARKER, addresses, gateway, reap_engines, worker


def check(a, directory):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    t = fixture(a, env, directory)
    roots = [directory / f"worker {i}" for i in range(2)]
    coord = directory / "coordinator"
    for path in [*roots, coord]:
        path.mkdir(mode=0o700)
    groups = f"SELECT k, x, count(*) AS n FROM {t} GROUP BY k,x"
    joined = f"""SELECT a.k, a.x, count(b.z) AS n FROM {t} a JOIN {t} b
                 ON a.k=b.k AND a.z<b.z GROUP BY a.k,a.x"""

    def ranked(source, keys):
        return f"""SELECT k,x,n,row_number() OVER (PARTITION BY {keys} ORDER BY n,k,x) AS rn
                   FROM ({source}) g ORDER BY k,x"""

    attempts, blocks, seals, lost = [], [], [], []

    def inspect(owner, path, body, headers):
        if "/block/" in path:
            blocks.append((path.split("/")[6], len(body)))
        if "/seal/" in path:
            seals.append((owner, path.split("/")[6]))
        if path == "/v1/query" and body.startswith(MARKER):
            plan = json.loads(body[len(MARKER):])
            if plan.get("retain"):
                identity = headers["Iceblood-Query-Id"]
                attempts.append((owner, identity))
                if owner == 0 and (fault == "abort" or (fault == "retry" and not lost)):
                    lost.append(identity)
                    return True
        return False

    with ExitStack() as stack:
        targets = addresses()
        urls = [stack.enter_context(gateway(addr, i, roots[i], cut=inspect)) for i, addr in enumerate(targets)]
        cpus = sorted(os.sched_getaffinity(0))
        for i, addr in enumerate(targets):
            stack.enter_context(worker(a.binary, host, cpus[i % len(cpus)], addr, roots[i], urls))
        for name, sql, expected, fault, extra in [
            ("join group window", ranked(joined, "k"), 1, "", []),
            ("finer consumer", ranked(joined, "x,k"), 1, "", []),
            ("permuted composite", ranked(groups, "x,k"), 1, "", []),
            ("key change", ranked(groups, "k"), 0, "", []),
            ("ranked with retries", ranked(joined, "k") + " LIMIT 128 OFFSET 11", 1, "retry", []),
            ("lost receipts", ranked(joined, "k"), 1, "abort", []),
            ("after abort", ranked(groups, "k,x"), 1, "", ["--native-batches", "--pipelined"]),
        ]:
            cmd = [a.binary, "--no-init", "--stats", "--memory", "512", "--workers", "2"]
            local = subprocess.run([*cmd, sql], capture_output=True, text=True, env=env, timeout=60, check=True)
            for reuse in (False, True):
                attempts.clear()
                blocks.clear()
                seals.clear()
                lost.clear()
                options = ["--reuse-partitions", *extra] if reuse else []
                run = subprocess.run([*cmd, "--distributed", ",".join(urls), "--exchange-dir", coord,
                                      "--stream-shuffle", "--worker-writes", "--distributed-chains", *options, sql],
                                     env=client, capture_output=True, text=True, timeout=90)
                if any(any(root.iterdir()) for root in [coord, *roots]):
                    raise RuntimeError(f"{name} leaked runs\n{run.stderr}")
                if reuse and fault == "abort":
                    if not run.returncode or run.stdout or len(lost) != 2:
                        raise RuntimeError(f"{name} published a failed attempt\n{run.stderr}")
                    continue
                if run.returncode or run.stdout != local.stdout:
                    raise RuntimeError(f"{name} differed from local output\n{run.stderr}")
                kept = int(reuse and expected)
                if (run.stderr.count("exchange reuse:") != kept or run.stderr.count("exchange relay:") != 1 - kept
                        or "distributed chain:" not in run.stderr):
                    raise RuntimeError(f"{name} incorrect placement\n{run.stderr}")
                if len(attempts) != kept * 2 + int(reuse and fault == "retry") or set(attempts) != set(seals):
                    raise RuntimeError(f"{name} incorrect attempts {attempts}, seals {seals}\n{run.stderr}")
                if set(i for _, i in attempts).intersection(i for i, _ in blocks):
                    raise RuntimeError(f"{name} retained data took an HTTP payload hop")
                measured = f"exchange stream: {len(blocks)} blocks, {sum(n for _, n in blocks)} bytes"
                if not blocks or measured not in run.stderr:
                    raise RuntimeError(f"{name} expected {measured}\n{run.stderr}")
            print("ok", name, len(local.stdout.splitlines()) - 1, "rows")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 2
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        check(args, Path(folder).resolve())
