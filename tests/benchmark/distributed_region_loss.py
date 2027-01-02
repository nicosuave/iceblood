#!/usr/bin/env python3
"""Lose a group relay after early window consumption on two real Linux workers.

    python3 tests/benchmark/distributed_region_loss.py ./iceblood
"""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading

from distributed_chain_tests import fixture
from distributed_exchange import paths
from distributed_receiver_tests import await_drain, workers
from distributed_stream import MARKER, reap_engines


class Probe:
    def __init__(self):
        self.lifecycle = []
        self.writers = []
        self.windows = [[], []]
        self.begun = []
        self.blocks = []
        self.seals = {}
        self.consumed = [threading.Event(), threading.Event()]
        self.other_relay = threading.Event()
        self.held = self.lost = None

    def reply(self, owner, path, body, headers):
        # The gateway has received the worker's complete successful reply.
        control = re.fullmatch(r"/v1/shuffle/(\w+)/(open|close)", path)
        if control:
            self.lifecycle.append((control[1], control[2], owner))
        drop = re.fullmatch(r"/v1/shuffle/(\w+)/drop/(\d+)/(\w+)", path)
        if drop:
            self.lifecycle.append((drop[1], "drop", owner, int(drop[2]), drop[3]))
        begin = re.fullmatch(r"/v1/shuffle/(\w+)/begin/(\d+)/(\w+)", path)
        if begin:
            self.begun.append((*begin.groups(), str(owner)))
            if begin[2] == "3":
                self.lifecycle.append((begin[1], "begin", owner, 3, begin[3]))
        seal = re.fullmatch(r"/v1/shuffle/(\w+)/seal/(\d+)/(\w+)/(\d+)/\d+/(\d+)/\d+", path)
        if seal:
            self.seals[seal.group(1, 2, 3, 4)] = int(seal[5])
        block = re.fullmatch(r"/v1/shuffle/(\w+)/block/(\d+)/(\w+)/(\d+)/(\d+)", path)
        if block:
            key = block.group(1, 2, 3, 4)
            self.blocks.append((key, int(block[5]), owner))
            # Relay 3 is the late group on peer 1. Hold a suffix ACK after
            # sealing so the worker cannot finish until both windows return.
            if owner == 1 and block[2] == "3" and key in self.seals and self.held is None:
                if all(event.wait(10) for event in [*self.consumed, self.other_relay]):
                    self.held = block[3]
        if path != "/v1/query":
            return False
        attempt = headers["Iceblood-Query-Id"]
        if not body.startswith(MARKER):
            self.windows[owner].append((attempt, paths(body.decode())))
            self.consumed[owner].set()
            return False
        task = json.loads(body[len(MARKER):])
        self.writers.append((task["query"], owner, attempt, task))
        if task.get("relay") and task["index"] == 2:
            self.other_relay.set()
        if attempt == self.held:
            self.lifecycle.append((task["query"], "loss", owner, task["index"], attempt))
            self.lost = attempt
            return True  # Truncate the relay's Arrow receipt, not the block ACK.
        return False

    def verify(self, roots, log):
        ids = [attempt for _, _, attempt, _ in self.writers]
        ids.extend(attempt for window in self.windows for attempt, _ in window)
        if not self.lost or len(ids) != 13 or not all(ids) or len(set(ids)) != len(ids):
            raise RuntimeError(f"missed late loss or missing/repeated attempts: {self.lost}, {ids}\n{log}")
        query = self.writers[0][0]
        expected = {(query, str(t["index"]), attempt, str(d)) for _, _, attempt, t in self.writers for d in range(2)}
        if set(self.begun) != expected or len(self.begun) != len(expected) or set(self.seals) != expected:
            raise RuntimeError(f"unexpected or unsealed writer attempts: {self.begun}\n{log}")
        scans, relays = {}, {}
        for q, owner, attempt, task in self.writers:
            k = task["index"]
            tasks = relays if task.get("relay") else scans
            if q != query or owner != k % 2 or k in tasks:
                raise RuntimeError(f"unexpected repeat or misplaced writer: {q}, {owner}, {k}\n{log}")
            if attempt != self.lost:
                tasks[k] = attempt
        if len(self.writers) != 7 or set(scans) != {0, 1} or set(relays) != set(range(4)):
            raise RuntimeError(f"missing or repeated scan or relay: {scans}, {relays}\n{log}")

        # Both peers must acknowledge removal of exactly the lost attempt
        # before either can begin receiving the replacement under this grant.
        events = self.lifecycle
        if (len(events) != 11 or sorted(events[:2]) != [(query, "open", d) for d in range(2)]
                or sorted(events[2:4]) != [(query, "begin", d, 3, self.lost) for d in range(2)]
                or events[4] != (query, "loss", 1, 3, self.lost)
                or sorted(events[5:7]) != [(query, "drop", d, 3, self.lost) for d in range(2)]
                or sorted(events[7:9]) != [(query, "begin", d, 3, relays[3]) for d in range(2)]
                or sorted(events[9:]) != [(query, "close", d) for d in range(2)]):
            raise RuntimeError(f"unexpected shuffle lifetime: {events}\n{log}")

        for d in range(2):
            # Scan runs survive intact. Peer 1 must read the very same late
            # scan runs a second time to recompute the lost group relay.
            prefix, suffix = self.lanes(query, roots[d], d, scans)
            groups = [sorted(paths(t["statement"])) for _, owner, _, t in self.writers if owner == d and t.get("relay")]
            if groups != [prefix, suffix] + ([suffix] if d == 1 else []):
                raise RuntimeError(f"unexpected group inputs at {d}: {groups}\n{log}")
            original, _ = self.lanes(query, roots[d], d, {**relays, 3: self.lost})
            prefix, suffix = self.lanes(query, roots[d], d, relays)
            ranks = [sorted(files) for _, files in self.windows[d]]
            if ranks != [original, prefix, suffix]:
                raise RuntimeError(f"unexpected window inputs at {d}: {ranks}\n{log}")

    def lanes(self, query, root, owner, tasks):
        # Native suffix runs may arrive before the seal, in descending order.
        lanes = [[], []]
        for k, attempt in tasks.items():
            key = query, str(k), attempt, str(owner)
            prefix = self.seals[key]
            runs = [n for src, n, dst in self.blocks if src == key and dst == owner]
            if not prefix or sorted(n for n in runs if n < prefix) != list(range(prefix)):
                raise RuntimeError(f"missing sealed prefix for {key}: {runs}")
            base = root / f"iceblood-shuffle-{query}" / f"p{k}-{attempt}" / "runs"
            for n in runs:
                lanes[n >= prefix].append(base / f"{owner}-{n}.parquet")
        if not all(lanes):
            raise RuntimeError(f"expected two nonempty lanes at {owner}: {lanes}")
        return sorted(lanes[0]), sorted(lanes[1])


def check(args, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    table = fixture(args, env, folder)
    sql = f"""SELECT k,x,n,row_number() OVER (PARTITION BY x ORDER BY k) AS rn
              FROM (SELECT k,x,count(*) AS n FROM {table} GROUP BY k,x) g ORDER BY x,k"""
    cmd = [args.binary, "--no-init", "--stats", "--memory", "1024", "--workers", "4"]
    local = subprocess.run([*cmd, sql], env=env, capture_output=True, timeout=90, check=True)
    groups = 4096 * 2 - 241  # Multiples of 17 have one NULL group instead of two.
    if len(local.stdout.splitlines()) != groups + 1:
        raise RuntimeError("unexpected reference group count")
    roots = [folder / name for name in ("left", "right", "coordinator")]
    for root in roots:
        root.mkdir(mode=0o700)
    probe = Probe()
    with workers(args.binary, dict(env, ICEBLOOD_TOKEN=token), roots, 2, probe.reply) as flags:
        result = subprocess.run([*cmd, *flags, "--distributed-chains", "--retry-exchange", sql],
                                env=dict(env, ICEBLOOD_WORKER_TOKEN=token), capture_output=True, timeout=90)
        log = result.stderr.decode(errors="replace")
        await_drain(roots[:2])
        if result.returncode or result.stdout != local.stdout or any(any(r.iterdir()) for r in roots):
            raise RuntimeError(f"unexpected status {result.returncode}, output or leftover runs\n{log}")
    probe.verify(roots, log)
    recovery = "exchange recovery: window, 1 writers replayed, 3 retained, 2 readers restarted"
    if (log.count("exchange recovery:") != 1 or recovery not in log
            or log.count("distributed chain: group -> window") != 1
            or "exchange barrier:" in log or "exchange stream:" not in log
            or f"exchange relay: 4 tasks, {groups} rows," not in log
            or f"{groups} result rows (window)" not in log
            or any(f"exchange pipeline: {op}, 2 early tasks, 2 late tasks," not in log for op in ("group", "window"))):
        raise RuntimeError(f"unexpected fallback or incomplete replay\n{log}")
    print("ok late group relay lost after early windows, one relay replayed, exact ranks and cleanup")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.set_defaults(workers=4)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp).resolve())
