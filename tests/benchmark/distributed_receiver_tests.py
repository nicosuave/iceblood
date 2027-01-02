#!/usr/bin/env python3
"""Require an owner to read an unsealed shuffle run on two real Linux workers.

    python3 tests/benchmark/distributed_receiver_tests.py ./iceblood
"""
import argparse
from contextlib import ExitStack, contextmanager
import ctypes
import os
from pathlib import Path
import re
import secrets
import select
import struct
import subprocess
import tempfile
import time

from distributed import invoke, snapshot
from distributed_stream import MARKER, addresses, gateway, reap_engines, worker


IN_ACCESS = 1


def watch_reads(directory):
    # Install before acknowledging /begin, even if the receiver is already polling.
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1")
    if libc.inotify_add_watch(fd, os.fsencode(directory), IN_ACCESS) < 0:
        os.close(fd)
        raise OSError(ctypes.get_errno(), f"inotify_add_watch {directory}")
    return fd


def await_drain(roots):
    # Close excludes new work immediately. A cancelled reader can still
    # own the files until it drains and the next two-second sweep runs.
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1")
    try:
        for root in roots:
            if libc.inotify_add_watch(fd, os.fsencode(root), 0x200) < 0:  # IN_DELETE
                raise OSError(ctypes.get_errno(), f"inotify_add_watch {root}")
        deadline = time.monotonic() + 5
        while any(any(root.iterdir()) for root in roots):
            if not select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
                break
            os.read(fd, 4096)
    finally:
        os.close(fd)


def read_before_ack(fd):
    # Only the server reads the worker's private files. A stat or rename
    # doesn't count. The producer needs our acknowledgement before sealing.
    deadline = time.monotonic() + 15
    while select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
        events = os.read(fd, 4096)
        pos = 0
        while pos < len(events):
            _, mask, _, size = struct.unpack_from("iIII", events, pos)
            pos += 16
            if mask & IN_ACCESS and events[pos:pos + size].rstrip(b"\0") == b"0-0.parquet":
                return True
            pos += size
    return False


class Probe:
    def __init__(self, root, hold=False, lose=False):
        self.root = root
        self.hold = hold
        self.lose = lose
        self.fd = None
        self.attempt = None
        self.read = False
        self.lost = False
        self.live = []
        self.seals = []
        self.receivers = []
        self.errors = []

    def reply(self, owner, path, body, headers):
        # gateway calls this after a successful response, before forwarding its body.
        if path == "/v1/query":
            if body.startswith(MARKER + b"RECEIVE "):
                self.receivers.append(owner)
            elif self.lose and body.startswith(MARKER) and headers["Iceblood-Query-Id"] == self.attempt:
                self.lost = True
                return True  # Truncate producer zero's final receipt.
        seal = re.fullmatch(r"/v1/shuffle/\w+/seal/\d+/\w+/\d+/(\d+)/(\d+)/\d+", path)
        if seal:
            self.seals.append((int(seal[1]), int(seal[2])))
        if path.endswith("/live"):
            self.live.append(path)
        if self.hold and owner == 0:
            begin = re.fullmatch(r"/v1/shuffle/(\w+)/begin/0/(\w+)", path)
            try:
                if begin:
                    self.attempt = begin[2]
                    runs = self.root / f"iceblood-shuffle-{begin[1]}" / f"p0-{self.attempt}" / "runs"
                    self.fd = watch_reads(runs)
                elif self.fd is not None and path.endswith(f"/block/0/{self.attempt}/0/0/live"):
                    self.read = read_before_ack(self.fd)
            except OSError as exc:
                self.errors.append(exc)
        return False

    def verify(self, kind, log):
        if self.errors:
            raise self.errors[0]
        if self.hold and not self.read:
            raise RuntimeError(f"owner zero never read producer zero's first run before its ACK\n{log}")
        if self.lose:
            if not self.lost:
                raise RuntimeError(f"missed producer receipt\n{log}")
            return
        if kind == "capacity":
            if (sorted(self.receivers) != [0, 1] or "exchange receiver: join, 0 tasks" not in log
                    or "12800000 rows before ranking" not in log):
                raise RuntimeError(f"expected both early owners to replay the sealed files\n{log}")
            return
        if kind in ("one slot", "DISTINCT"):
            if self.live or self.receivers or "exchange receiver:" in log or "exchange pipeline: group," not in log:
                raise RuntimeError(f"expected sealed groups for {kind}\n{log}")
            return
        rows = sum(r for r, _ in self.seals)
        blocks = sum(n for _, n in self.seals)
        match = re.search(rf"^exchange receiver: {kind}, 2 tasks, {rows} rows, {blocks} blocks, (\d+) before seal$", log, re.M)
        if (sorted(self.receivers) != [0, 1] or len(self.seals) != (4 if kind == "group" else 8)
                or len(self.live) != blocks or not match or int(match[1]) > blocks or (self.hold and int(match[1]) == 0)):
            raise RuntimeError(f"receiver totals disagree with {self.seals} or missing pre-seal progress\n{log}")
        print("ok", match[0])


def fixture(a, env, folder):
    # Every file repeats the keys. Include a NULL group, all-NULL
    # measures and duplicate keys on both sides of the join. NULL keys
    # have the largest z, so a spurious NULL match changes the top 100.
    ddl = ["CREATE TABLE t (k BIGINT, x BIGINT, z BIGINT)"]
    for f in range(4):
        ddl.append(f"""INSERT INTO t SELECT CASE WHEN i >= 8 THEN i-87500 END,
                        CASE WHEN i >= 16 AND (i+{f})%5 <> 0 THEN i-87500-2*{f} END,
                        {175000 * (f + 1)} - i FROM range(175000) r(i)""")
    invoke(a.binary, env, ";".join(ddl), 4, folder=folder)
    return snapshot(folder)


@contextmanager
def workers(binary, host, roots, slots, reply):
    with ExitStack() as stack:
        targets = addresses()
        urls = [stack.enter_context(gateway(addr, i, roots[i], cut=reply)) for i, addr in enumerate(targets)]
        for i, cpu in enumerate(sorted(os.sched_getaffinity(0))[:2]):
            stack.enter_context(worker(binary, host, cpu, targets[i], roots[i], urls, queries=slots))
        yield ["--distributed", ",".join(urls), "--exchange-dir", roots[2], "--worker-writes",
               "--stream-shuffle", "--pipelined", "--native-batches", "--incremental-receivers"]


def check(a, folder, probe_factory=Probe, extra=()):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    table = fixture(a, env, folder)
    group = f"SELECT k,count(*),min(x),max(x) FROM {table} GROUP BY k ORDER BY count(*) DESC,k LIMIT 100"
    join = f"SELECT a.z,b.z FROM {table} a JOIN {table} b ON a.k=b.k AND a.z<b.z ORDER BY b.z DESC,a.z LIMIT 100"
    distinct = f"SELECT k,count(DISTINCT x) FROM {table} GROUP BY k ORDER BY k LIMIT 100"
    full_group = f"SELECT k,count(*),count(x),min(x),max(x) FROM {table} GROUP BY k ORDER BY k"
    full_join = f"SELECT a.z,b.z FROM {table} a JOIN {table} b ON a.k=b.k AND b.z<a.z ORDER BY a.z,b.z"
    # 8,000 keys with 40 occurrences each. Both early joins exceed their
    # result allowance. Check that the ordinary owner replays each run once.
    many = folder / "many"
    many.mkdir()
    ddl = ["CREATE TABLE t (k BIGINT, z BIGINT)"]
    ddl.extend(f"INSERT INTO t SELECT i%8000, i+{80000*f} FROM range(80000) r(i)" for f in range(4))
    invoke(a.binary, env, ";".join(ddl), 4, folder=many)
    other = snapshot(many)
    capacity = f"SELECT a.z,b.z FROM {other} a JOIN {other} b ON a.k=b.k ORDER BY b.z DESC,a.z LIMIT 100"
    roots = [folder / name for name in ("left", "right", "coordinator")]
    for root in roots:
        root.mkdir(mode=0o700)
    cmd = [a.binary, "--no-init", "--memory", "512", "--workers", "4", "--stats"]

    for flag in ("--pipelined", "--native-batches"):
        denied = subprocess.run([*cmd, "--incremental-receivers", flag, "SELECT 1"], env=env,
                                capture_output=True, timeout=10)
        if not denied.returncode or b"--incremental-receivers requires" not in denied.stderr:
            raise RuntimeError(f"expected missing prerequisite with {flag}\n{denied.stderr!r}")

    def reply(*args):
        return probe.reply(*args)

    for slots, cases in [(2, [("group", group, True), ("group", group, False),
                              ("join", join, False), ("group", full_group, False),
                              ("join", full_join, False), ("capacity", capacity, False),
                              ("DISTINCT", distinct, False)]),
                         (1, [("one slot", group, False)])]:
        with workers(a.binary, host, roots, slots, reply) as flags:
            for kind, sql, lose in cases:
                probe = probe_factory(roots[0], hold=kind == "group" and sql == group, lose=lose)
                try:
                    run = subprocess.run([*cmd, *flags, *extra, sql], env=client, capture_output=True, timeout=90)
                finally:
                    if probe.fd is not None:
                        os.close(probe.fd)
                log = run.stderr.decode(errors="replace")
                if any(any(root.iterdir()) for root in roots):
                    raise RuntimeError(f"exchange files left after {kind}\n{log}")
                probe.verify(kind, log)
                if lose:
                    if not run.returncode or run.stdout or "distributed worker:" not in log or "exchange stream:" in log:
                        raise RuntimeError(f"lost receipt didn't abort before publication\n{log}")
                    print("ok lost receipt after pre-seal read, no output or leaked runs")
                    continue
                local = subprocess.run([*cmd, sql], env=env, capture_output=True, timeout=90, check=True)
                expected = {full_group: 174993, full_join: 1049952}.get(sql, 100)
                if run.returncode or run.stdout != local.stdout or len(local.stdout.splitlines()) != expected + 1:
                    raise RuntimeError(f"{kind} differs from local execution\n{log}")
                print("ok", kind, expected, "rows matched local output")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp).resolve())
