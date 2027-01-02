#!/usr/bin/env python3
"""Drop live transport replies and shared producer receipts on two workers.

    python3 tests/benchmark/distributed_recovery_tests.py ./iceblood
"""
import argparse
from collections import Counter
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

from distributed_receiver_tests import await_drain, fixture, workers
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
        if fault != "shared":
            await_drain(roots[:2])
        if (any(any(r.iterdir()) for r in roots) or (p.returncode == 0) != expected
                or p.stdout != (local.stdout if expected else b"")):
            raise RuntimeError(f"{fault} unexpected output, cleanup or status {p.returncode}\n{log}")
        return log

    events, attempts, losses = [], [], []
    live, dropped = [], []

    def cut(owner, path, body, headers):
        if path.endswith(("/open", "/close")):
            events.append((path.split("/")[-1], owner, path.split("/")[-2]))
            if fault == "cleanup" and owner == 0 and path.endswith("/close"):
                losses.append("cleanup")
                return True
        if "/drop/" in path:
            dropped.append((owner, path.split("/")[-1]))
            if fault == "drop" and owner == 0:
                return True
        if path != "/v1/query" or not body.startswith(MARKER):
            return False
        if body.startswith(MARKER + b"RECEIVE "):
            if fault in ("receiver", "disk-reader") and owner == 0 and not losses:
                losses.append("receiver")
                return True
            return False
        request = json.loads(body[len(MARKER):])
        index = request["index"]
        kind = "relay" if request.get("relay") else "scan"
        attempt = headers["Iceblood-Query-Id"]
        live.append((kind, index, attempt))
        if fault == "both" and kind == "relay" and ((index == 0 and not losses) or (index == 2 and len(losses) == 1)):
            losses.append(attempt)
            return True
        if ((fault == "disk-writer" and kind == "scan" and index == 0)
                or (fault == "early" and kind == "relay" and index == 0)
                or (fault in ("late", "twice", "drop") and kind == "relay" and index == 2)):
            if not losses or fault == "twice":
                losses.append(attempt)
                return True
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
            # Every generation must close on both peers before replay.
            # Close requests run concurrently, so only their mutual order can vary.
            observed = []
            for i in range(0, len(events), 4):
                observed.extend(events[i:i + 2])
                observed.extend(sorted(events[i + 2:i + 4]))
            if (len(set(generations)) != 1 + int(replay) or observed != ordered
                    or (fault == "quota" and "spill quota" not in log)
                    or (fault != "quota" and not losses)
                    or (fault in ("persistent", "cleanup") and len(losses) != 2)
                    or (fault in ("producer", "receiver") and log.count("exchange recovery:") != 1)
                    or (replay and len({qid for _, _, qid in attempts}) != len(attempts))):
                raise RuntimeError(f"{fault} lifecycle {events} / {losses} / {attempts}\n{log}")
            print("ok", fault, len(generations), "generations, cleanup and publication")

        # A disk-backed receiver can replay its sealed input. A lost relay
        # must leave earlier scan and sibling relay receipts in place, even
        # when the consumer has already delivered its speculative prefix.
        original = sql, local
        for fault in ("disk-reader", "disk-writer", "early", "late", "both", "twice", "drop"):
            if fault == "early":
                sql = ("select x,count(*),max(n),sum(n) from "
                       f"(select k,x,count(*) as n from {table} group by k,x) g group by x order by x")
                local = subprocess.run([*cmd, sql], env=env, capture_output=True, timeout=90, check=True)
            events.clear()
            live.clear()
            dropped.clear()
            losses.clear()
            chain = not fault.startswith("disk-")
            success = fault not in ("twice", "drop")
            log = run([*flags, "--retry-exchange", "--distributed-chains"], success)
            expected = Counter({("scan", 0): 1, ("scan", 1): 1})
            if chain:
                expected.update(("relay", i) for i in range(4))
            if fault == "disk-writer":
                expected["scan", 0] += 1
            if chain and fault != "drop":
                expected["relay", 0 if fault == "early" else 2] += 1
            if fault == "both":
                expected["relay", 0] += 1
            actual = Counter((kind, index) for kind, index, _ in live)
            opened = [qid for event, _, qid in events if event == "open"]
            closed = [qid for event, _, qid in events if event == "close"]
            discarded = [] if fault == "disk-reader" else losses[:2 if fault == "both" else 1]
            if (len(losses) != (2 if fault in ("twice", "both") else 1)
                    or len(opened) != 2 or len(set(opened)) != 1 or closed != opened
                    or actual != expected or len({qid for _, _, qid in live}) != len(live)
                    or sorted(dropped) != sorted((i, qid) for qid in discarded for i in range(2))
                    or (success and log.count("exchange recovery:") != len(losses))
                    or (success and chain and "distributed chain: group -> group" not in log)):
                raise RuntimeError(f"{fault} lifecycle {events} / {losses} / {live} / {dropped}\n{log}")
            print("ok", fault, "one shuffle, retained checkpoints, bounded replay and exact publication")
        sql, local = original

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
