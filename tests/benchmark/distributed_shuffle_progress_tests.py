#!/usr/bin/env python3
"""Delay a real shuffle ACK until the same producer advances another destination.

    python3 tests/benchmark/distributed_shuffle_progress_tests.py ./iceblood
"""
import argparse
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading

from distributed_receiver_tests import await_drain, reap_engines, workers
from distributed_stream import exchange_table, snapshot


class Probe:
    """The gateway calls reply after a successful write and before returning its ACK."""

    def __init__(self, lose, buffered=False):
        self.lose = lose
        self.buffered = buffered
        self.begun = threading.Event()
        self.held = threading.Event()
        self.advanced = threading.Event()
        self.closed = threading.Event()
        self.released = threading.Event()
        self.sealed = threading.Event()
        self.runs = [[], []]
        self.seals = {}
        self.errors = []
        self.attempt = None

    def wait(self, event, message):
        if not event.wait(10):
            self.errors.append(message)

    def reply(self, owner, path, body, headers):
        begin = re.fullmatch(r"/v1/shuffle/(\w+)/begin/0/(\w+)", path)
        if begin:
            if owner == 0:
                if self.attempt is not None:
                    self.errors.append("unexpected producer replay")
                self.attempt = begin[2]
                self.wait(self.begun, "the second begin waited for the first ACK")
            else:
                self.begun.set()
        if path.endswith("/close"):
            self.closed.set()
        # The next pull proves the reader executed runs 0 through 18.
        # With both native lanes populated, owner zero has 36 pending
        # blocks behind its withheld ACK by the time run 18 is produced.
        if self.buffered and owner == 1 and path.endswith(f"/pull/0/{self.attempt}/1/19"):
            self.advanced.set()
        block = re.fullmatch(r"/v1/shuffle/\w+/block/0/(\w+)/(\d+)/(\d+)(/live|/memory)?", path)
        seal = re.fullmatch(r"/v1/shuffle/\w+/seal/0/(\w+)/(\d+)/\d+/(\d+)/\d+", path)
        if seal and seal[1] == self.attempt:
            if not self.released.is_set() or owner in self.seals or int(seal[2]) != owner:
                self.errors.append(f"unexpected seal {path}")
            self.seals[owner] = int(seal[3])
            if owner == 0:
                self.wait(self.sealed, "the second seal waited for the first ACK")
            else:
                self.sealed.set()
        if not block or block[1] != self.attempt:
            return False
        run = int(block[3])
        if int(block[2]) != owner or (owner == 0 and self.held.is_set() and not self.released.is_set()):
            self.errors.append(f"misrouted or overlapping POST {path}")
        self.runs[owner].append((run, bool(block[4])))
        if run == 0:
            if owner == 0:
                self.held.set()
                self.wait(self.advanced, "owner one did not advance while owner zero was blocked")
                if self.lose:
                    self.wait(self.closed, "a failed POST did not cancel its blocked sibling")
                self.released.set()
            else:
                self.wait(self.held, "owner zero did not start while owner one was blocked")
        if not self.buffered and owner == 1 and run == 3:
            self.advanced.set()
            return self.lose  # Truncate the ACK, with owner zero still blocked.
        return False

    def verify(self, live):
        self.wait(self.released, "missed producer zero's first block")
        if self.errors or not self.advanced.is_set():
            raise RuntimeError(f"shuffle progress failed: {self.errors}, runs {self.runs}")
        if self.lose:
            if self.seals or len(self.runs[0]) != 1 or not self.closed.is_set():
                raise RuntimeError(f"failed writer advanced or sealed: {self.runs}, {self.seals}")
            return
        for owner, runs in enumerate(self.runs):
            prefix = self.seals.get(owner, 0)
            if live:
                early = [n for n, marked in runs if marked]
                late = [n for n, marked in runs if not marked]
                ordered = early == list(range(prefix)) and late == list(range(8191, 8191 - len(late), -1))
            else:
                ordered = runs == [(i, False) for i in range(len(runs))]
            if prefix < (19 if self.buffered else 4) or not ordered:
                raise RuntimeError(f"bad owner {owner} run order or seal: {runs}, {self.seals}")


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    # Four files per producer require at least 19 native batches of up
    # to 65,536 rows. Every file spreads its keys across all four lanes.
    exchange_table(a, env, folder)
    table = snapshot(folder)
    sql = f"SELECT k,count(*),min(x),max(x) FROM {table} GROUP BY k ORDER BY count(*) DESC,k LIMIT 100"
    cmd = [a.binary, "--no-init", "--memory", "512", "--workers", "4", "--stats"]
    local = subprocess.run([*cmd, sql], env=env, check=True, timeout=90, capture_output=True)
    roots = [folder / name for name in ("left", "right", "coordinator")]
    for root in roots:
        root.mkdir(mode=0o700)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    probe = Probe(False)
    with workers(a.binary, host, roots, 2, lambda *args: probe.reply(*args)) as flags:
        for live, lose, buffered in [(True, True, False), (True, False, False), (False, False, False),
                                     (True, False, True)]:
            probe = Probe(lose, buffered)
            mode = flags if live else [f for f in flags if f not in ("--native-batches", "--incremental-receivers")]
            if buffered:
                mode = [*mode, "--receiver-memory-mb", "4"]
            run = subprocess.run([*cmd, *mode, sql], env=client, timeout=90, capture_output=True)
            log = run.stderr.decode(errors="replace")
            if lose:
                await_drain(roots[:2])
            if any(any(root.iterdir()) for root in roots):
                raise RuntimeError(f"leaked shuffle files\n{log}")
            probe.verify(live)
            if lose:
                if not run.returncode or run.stdout or "distributed worker:" not in log or "exchange stream:" in log:
                    raise RuntimeError(f"lost acknowledgement did not abort before publication\n{log}")
                print("ok lost ACK cancelled the blocked sibling without sealing or publishing")
            else:
                marker = "exchange receiver: group, 2 tasks" if live else "exchange pipeline: group,"
                if run.returncode or run.stdout != local.stdout or marker not in log:
                    raise RuntimeError(f"unexpected fallback, error or result\n{log}")
                if buffered:
                    print("ok live owner executed 19 blocks while its sibling held the first ACK")
                else:
                    print("ok", marker, "independent progress, ordered runs, complete seals and exact local result")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.set_defaults(files=8, rows=300000, workers=4)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp).resolve())
