#!/usr/bin/env python3
"""Drop live transport replies and shared producer receipts on two workers.

    python3 tests/benchmark/distributed_recovery_tests.py ./iceblood
"""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

from distributed_receiver_tests import fixture, workers
from distributed_stream import MARKER, addresses, gateway, reap_engines, worker


def check(args, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    table = fixture(args, env, folder)
    sql = f"SELECT k,count(*),min(x),max(x) FROM {table} GROUP BY k ORDER BY k"
    cmd = [args.binary, "--no-init", "--stats", "--memory", "512", "--workers", "4"]
    local = subprocess.run([*cmd, sql], env=env, capture_output=True, timeout=90, check=True)
    if len(local.stdout.splitlines()) != 174994:
        raise RuntimeError("unexpected reference groups")
    roots = [folder / name for name in ("a", "b", "coordinator")]
    for root in roots:
        root.mkdir(mode=0o700)

    def run(flags, expected):
        p = subprocess.run([*cmd, *flags, sql], env=client, capture_output=True, timeout=90)
        log = p.stderr.decode(errors="replace")
        if (any(any(r.iterdir()) for r in roots) or (p.returncode == 0) != expected
                or p.stdout != (local.stdout if expected else b"")):
            raise RuntimeError(f"{fault} unexpected output, cleanup or status {p.returncode}\n{log}")
        return log

    events, attempts, losses = [], [], []

    def cut(owner, path, body, headers):
        if path.endswith(("/open", "/close")):
            events.append((path.split("/")[-1], owner, path.split("/")[-2]))
            if fault == "cleanup" and owner == 0 and path.endswith("/close"):
                losses.append("cleanup")
                return True
        if path != "/v1/query" or not body.startswith(MARKER):
            return False
        if body.startswith(MARKER + b"RECEIVE "):
            if fault == "receiver" and owner == 0 and not losses:
                losses.append("receiver")
                return True
            return False
        request = json.loads(body[len(MARKER):])
        if request["index"] != 0:
            return False
        attempts.append((owner, request["query"], headers["Iceblood-Query-Id"]))
        if fault in ("producer", "disabled", "cleanup", "persistent", "shared") and (not losses or fault == "persistent"):
            losses.append("producer")
            return True
        return False

    with workers(args.binary, host, roots, 2, cut) as flags:
        for fault in ("disabled", "producer", "receiver", "persistent", "cleanup", "quota"):
            events.clear()
            attempts.clear()
            losses.clear()
            extra = [] if fault == "disabled" else ["--retry-exchange"]
            if fault == "quota":
                extra.extend(["--exchange-mb", "1"])
            replay = fault in ("producer", "receiver", "persistent")
            log = run([*flags, *extra, "--receiver-memory-mb", "16"], fault in ("producer", "receiver"))
            generations = [qid for event, i, qid in events if event == "open" and i == 0]
            ordered = [(event, i, qid) for qid in generations for event in ("open", "close") for i in range(2)]
            if (len(set(generations)) != 1 + int(replay) or events != ordered
                    or (fault == "quota" and "spill quota" not in log)
                    or (fault != "quota" and not losses)
                    or (fault in ("persistent", "cleanup") and len(losses) != 2)
                    or (fault in ("producer", "receiver") and log.count("exchange recovery:") != 1)
                    or (replay and len({qid for _, _, qid in attempts}) != len(attempts))):
                raise RuntimeError(f"{fault} lifecycle {events} / {losses} / {attempts}\n{log}")
            print("ok", fault, len(generations), "generations, cleanup and publication")

    fault = "shared"
    attempts.clear()
    losses.clear()
    with ExitStack() as stack:
        targets = addresses()
        urls = [stack.enter_context(gateway(addr, i, roots[2], cut=cut)) for i, addr in enumerate(targets)]
        for i, cpu in enumerate(sorted(os.sched_getaffinity(0))[:2]):
            stack.enter_context(worker(args.binary, host, cpu, targets[i], roots[2], [], queries=2))
        flags = ["--distributed", ",".join(urls), "--exchange-dir", roots[2], "--worker-writes", "--retry-exchange"]
        log = run(flags, True)
        if (len(attempts) != 2 or attempts[0][0] == attempts[1][0] or attempts[0][1] != attempts[1][1]
                or attempts[0][2] == attempts[1][2] or "1 retries" not in log):
            raise RuntimeError(f"shared-storage retry did not change workers exclusively: {attempts}\n{log}")
        print("ok shared-storage failover, one new producer, exact groups")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp).resolve())
