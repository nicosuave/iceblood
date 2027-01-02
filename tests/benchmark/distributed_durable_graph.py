#!/usr/bin/env python3
"""Crash a coordinator while sealing a shared table or rehashing a reader.

    python3 tests/benchmark/distributed_durable_graph.py ./iceblood

Requires Linux with procfs, pidfds and shared storage with locking and atomic links.
"""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading

from distributed import invoke, reap_engines, server
from distributed_adaptive import cases, fixture
from distributed_coordinator_loss import record, wait_for
from distributed_stream import MARKER, gateway
from distributed_worker_loss import stop_worker


def exercise(a, hosts, root, client, case, reference, writes, *, lose_worker=False):
    name, sql, signals, reads = case
    # The n=4 left side of the asymmetric join occupies exactly one bucket.
    expected_owners = 1 if name == "different keys" else 2
    held = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    producers = []
    owners = []

    def observe(worker, path, body, headers):
        if path != "/v1/query":
            return False
        with lock:
            attempt = headers["Iceblood-Query-Id"]
            if not body.startswith(MARKER):
                owners.append(attempt)
                return False
            request = json.loads(body[len(MARKER):])
            producers.append((attempt, worker, request))
            block = len(producers) == writes
        if block:
            held.set()
            release.wait(45)
        return False

    qid = secrets.token_hex(16)
    journal = root / f"iceblood-exchange-{qid}"
    with ExitStack() as stack:
        urls = [stack.enter_context(gateway(url.removeprefix("http://"), i, root, cut=observe))
                for i, (url, _) in enumerate(hosts)]
        cmd = [a.binary, "--no-init", "--workers", "4", "--stats", "--memory", "512",
               "--worker-writes", "--typed-fragments", "--native-fragments", "--reuse-partitions",
               "--adaptive-stages", "--durable-id", qid, "--exchange-dir", root, "--distributed", ",".join(urls), sql]
        proc = subprocess.Popen(cmd, env=client, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            wait_for(proc, held.is_set, f"{name} response")
            wait_for(proc, lambda: len(list(journal.glob("producer-*.winner"))) == writes - 1, f"{name} commits")
            saved = {p: p.read_bytes() for p in journal.glob("producer-*.winner")}
            if {record(p)["attempt"] for p in saved} != {p[0] for p in producers[:-1]} or owners:
                raise RuntimeError(f"{name} incomplete barrier")
            proc.kill()
            out, _ = proc.communicate(timeout=10)
            if proc.returncode != -9 or out or (journal / "result").exists():
                raise RuntimeError(f"{name} premature result")
        finally:
            release.set()
            if proc.poll() is None:
                proc.kill()
                proc.communicate(timeout=10)

        if lose_worker:
            # Lose the physical worker holding the stale response too. Preserve
            # its logical partition number when the survivor finishes the task.
            stop_worker(hosts[producers[-1][1]][1])
        resumed = subprocess.run(cmd, env=client, text=True, capture_output=True, timeout=90)
        trace = resumed.stderr
        if (resumed.returncode or resumed.stdout != reference or
                f"durable producers: {writes - 1} restored of {writes}" not in trace or
                sorted(re.findall(r"^remote read: stage \d+, (\w+),", trace, re.M)) != sorted(reads) or
                any(not re.search(pattern, trace) for pattern in signals)):
            raise RuntimeError(f"{name} result or layout differed after takeover\n{trace}")
        if lose_worker and producers[-1][1] == producers[writes - 1][1]:
            raise RuntimeError(f"{name} task did not move to the survivor")
        if (len(producers) != writes + 1 or len(owners) != expected_owners or
                any(p.read_bytes() != content for p, content in saved.items()) or
                len({p[0] for p in producers} | set(owners)) != writes + 1 + expected_owners):
            raise RuntimeError(f"{name} repeated work or reused stale attempt")
        if {w for _, w, task in producers if task.get("operators")} != {0, 1}:
            raise RuntimeError(f"{name} both workers must execute native scans")
        if not all(task.get("retain") for _, _, task in producers[2:4]):
            raise RuntimeError(f"{name} shared groups were not retained")
        actual = {record(p)["attempt"] for p in journal.glob("producer-*.winner")}
        if actual != {p[0] for p in producers} - {producers[writes - 1][0]}:
            raise RuntimeError(f"{name} committed the wrong producer")
        action = "relocated" if lose_worker else "retried"
        print("ok", name, f"{writes - 1}/{writes} producers restored, 1 {action},",
              len(owners), "owner tasks,", len(reference.splitlines()) - 1, "rows")


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    root = folder / "shared"
    root.mkdir(mode=0o700)
    table = fixture(a, env, folder)
    with ExitStack() as stack:
        hosts = [stack.enter_context(server(a, dict(env, ICEBLOOD_TOKEN=token), extra=["--exchange-root", root]))
                 for _ in range(2)]
        # Two scans, two group owners, optionally two additional runs.
        plans = {case[0]: case for case in cases(table)}
        for name, writes in [("fork", 4), ("HAVING before a fork", 6), ("different keys", 6)]:
            case = plans[name]
            reference = invoke(a.binary, env, case[1], a.workers)[0].stdout
            exercise(a, hosts, root, dict(env, ICEBLOOD_WORKER_TOKEN=token), case, reference,
                     writes, lose_worker=name == "different keys")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as d:
        check(args, Path(d).resolve())
