#!/usr/bin/env python3
"""Kill the leader after a committed producer or owner. Check takeover and replay.

    python3 tests/benchmark/distributed_coordinator_loss.py ./iceblood

Requires Linux procfs and a local filesystem with locks, links and fsync.
"""
import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading
import time

from distributed import invoke, reap_engines, server, snapshot
from distributed_chain_tests import fixture
from distributed_stream import MARKER, gateway
from distributed_worker_loss import stop_worker


def record(path):
    digest, data = path.read_bytes().split(b"\n", 1)
    if digest.decode().lower() != hashlib.sha256(data).hexdigest():
        raise RuntimeError(f"torn record: {path}")
    return json.loads(data)


def wait_for(proc, predicate, label):
    deadline = time.monotonic() + 20
    while not predicate():
        if proc.poll() is not None:
            raise RuntimeError(f"{label}: exited {proc.returncode}\n{proc.communicate()[1].decode()}")
        if time.monotonic() > deadline:
            raise RuntimeError(f"timed out waiting for {label}")
        time.sleep(0.01)


def opened(proc, path):
    for fd in Path(f"/proc/{proc.pid}/fd").glob("*"):
        try:
            if fd.samefile(path):
                return True
        except FileNotFoundError:
            pass  # A different fd was closed during the walk.
    return False


@contextmanager
def corrupt(path):
    with path.open("r+b") as f:
        byte = f.read(1)
        if not byte:
            raise RuntimeError(f"expected a nonempty file: {path}")
        f.seek(0)
        f.write(bytes([byte[0] ^ 1]))
    try:
        yield
    finally:
        with path.open("r+b") as f:
            f.write(byte)


class Barrier:
    """Keep one fully executed but unacknowledged sibling across leader death."""

    def __init__(self, kind, block_at=2):
        self.kind = kind
        self.block_at = block_at
        self.reached = threading.Event()
        self.release = threading.Event()
        self.calls = []
        self.tasks = []
        self.requests = {}
        self.lock = threading.Lock()

    def observe(self, worker, path, body, headers):
        with self.lock:
            self.calls.append(path)
            if path != "/v1/query":
                return False
            kind = "producer" if body.startswith(MARKER) else "owner"
            attempt = headers["Iceblood-Query-Id"]
            self.tasks.append((kind, worker, attempt))
            self.requests[attempt] = body
            block = kind == self.kind and sum(k == kind for k, _, _ in self.tasks) == self.block_at
        if block:
            self.reached.set()
            self.release.wait(45)
        return False


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    table = fixture(a, env, folder)
    sql = f"SELECT k,x,count(*) AS n FROM {table} GROUP BY k,x ORDER BY k,x"
    reference = invoke(a.binary, env, sql, a.workers)[0].stdout.encode()
    if len(reference.splitlines()) != 7952:
        raise RuntimeError("unexpected reference group count")
    root = folder / "shared"
    root.mkdir(mode=0o700)
    with ExitStack() as stack:
        hosts = [stack.enter_context(server(a, host, extra=["--exchange-root", root])) for _ in range(2)]
        completed = []
        for kind in ("producer", "owner"):
            for damage in (False, True):
                result = exercise(stack, hosts, root, a, client, sql, reference, kind, damage)
                if not damage:
                    completed.append(result)
        # Resume a partial three-way scan with two physical workers. All
        # three hash owners still have to run against the original layout.
        with server(a, host, extra=["--exchange-root", root]) as third:
            exercise(stack, [*hosts, third], root, a, client, sql, reference, "producer", False, narrow=True)
        # Each raw scan sends more than the inline 4 MiB IPC budget. Force
        # multiple batches and rebuild the local spill from owner checkpoints.
        large = folder / "raw"
        large.mkdir()
        ddl = ["CREATE TABLE t (k BIGINT, x BIGINT, z BIGINT, seq BIGINT)"]
        for i in range(2):
            ddl.append(f"INSERT INTO t SELECT i % 17, i * 3, i * 2, i * 2 + {i} FROM range(200000) t(i)")
        invoke(a.binary, env, ";".join(ddl), a.workers, folder=large)
        raw = f"SELECT count(distinct k),count(distinct seq),sum(x),max(z) FROM {snapshot(large)}"
        summary = invoke(a.binary, env, raw, a.workers)[0].stdout.encode()
        completed.append(exercise(stack, hosts, root, a, client, raw, summary, "owner", False, gather="raw"))
        gather = f"SELECT sum(z),min(k),max(x) FROM {table} WHERE y<64"
        scalar = invoke(a.binary, env, gather, a.workers)[0].stdout.encode()
        exercise(stack, hosts, root, a, client, gather, scalar, "owner", False, gather="scalar")
        # Both workers have now exited. Exercise zero-peer preflight for a
        # full exchange, and rebuild a multi-batch spill with no remote input.
        for cmd, journal, answer in completed:
            (journal / "result").rename(journal / "previous-result")
            offline = subprocess.run(cmd, capture_output=True, env=client, timeout=90)
            if offline.returncode or offline.stdout != answer or not (journal / "result").is_file():
                raise RuntimeError(f"failed offline reconstruction\n{offline.stderr.decode()}")
        print("ok", "rebuilt group and multi-batch raw spill with all workers dead")


def exercise(stack, hosts, root, a, client, sql, reference, kind, damage, *, gather=None, narrow=False):
    width = len(hosts)
    gate = Barrier(kind, width)
    urls = [stack.enter_context(gateway(url.removeprefix("http://"), i, root, cut=gate.observe))
            for i, (url, _) in enumerate(hosts)]
    qid = secrets.token_hex(16)
    journal = root / f"iceblood-exchange-{qid}"
    memory = "128" if gather == "raw" else "512"
    cmd = [a.binary, "--no-init", "--workers", "4", "--stats", "--memory", memory, "--worker-writes",
           "--typed-fragments", "--durable-id", qid, "--exchange-dir", root, "--distributed", ",".join(urls)]

    def expect_failure(query, *, fresh=False):
        args = cmd.copy()
        if fresh:
            args[args.index(qid)] = secrets.token_hex(16)
        run = subprocess.run([*args, query], capture_output=True, env=client, timeout=90)
        if run.returncode <= 0 or run.stdout:
            raise RuntimeError(f"unsafe publication or crash: {run.returncode}\n{run.stderr.decode()}")

    def start():
        return subprocess.Popen([*cmd, sql], env=client, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    primary = start()
    standby = None
    try:
        wait_for(primary, gate.reached.is_set, f"blocked {kind} response")
        pattern = f"{kind}-*.winner"
        wait_for(primary, lambda: len(list(journal.glob(pattern))) == width - 1, f"{kind} commits")
        saved = {path: path.read_bytes() for path in journal.glob(pattern)}
        winner = next(iter(saved))
        previous = saved[winner]
        info = record(winner)
        completed = info["attempt"]
        *accepted, waiting = [q for k, _, q in gate.tasks if k == kind]
        if {record(path)["attempt"] for path in saved} != set(accepted) or (journal / "result").exists():
            raise RuntimeError(f"premature or stale publication: {info}")
        if gather == "raw" and (len(info["files"]) < 2 or sum(f["bytes"] for f in info["files"]) <= 4 * 1024**2):
            raise RuntimeError("raw spill did not exceed the inline IPC budget")
        first_answer, = journal.glob("answer-*.csv")
        if not damage:
            requests = len(gate.calls)
            if narrow:
                cmd[-1] = ",".join(urls[:2])
            standby = start()
            wait_for(standby, lambda: opened(standby, journal / "coordinator.lock"), "standby lock")
            time.sleep(0.1)
            if (standby.poll() is not None or list(journal.glob("answer-*.csv")) != [first_answer]
                    or requests != len(gate.calls)):
                raise RuntimeError("standby dispatched work while primary held the lock")
        if gather == "scalar":
            # Leave the old reply behind the gate while the standby acquires
            # the lock. Its missing scalar partial must run on the survivor.
            lost_peer = gate.tasks[-1][1]
            stop_worker(hosts[lost_peer][1])
        primary.kill()
        output, _ = primary.communicate(timeout=10)
        if output or primary.returncode != -9:
            raise RuntimeError("leader published partial output before losing its lease")
        gate.release.set()
        if damage:
            directory = journal / f"p{info['index']}-{completed}"
            data = next(f for f in directory.rglob("*") if f.is_file() and f.stat().st_size)
            with corrupt(winner):
                expect_failure(sql)
                if (journal / "result").exists():
                    raise RuntimeError("published result with damaged descriptor")
            if kind == "owner":
                with corrupt(data):
                    expect_failure(sql)
                    if (journal / "result").exists():
                        raise RuntimeError("published result with damaged owner")
                print("ok corrupt descriptor and damaged owner both refused")
                return
            # Lose one elected run and corrupt another without changing its size.
            # A mismatch in the last digest must prevent installing even the first.
            paths = sorted((directory / "runs").glob("*.parquet"))
            original = {path: path.read_bytes() for path in paths}
            first, last = paths[0], paths[-1]
            if first == last:
                raise RuntimeError("repair test requires two producer partitions")
            first.unlink()
            bad = bytes([original[last][0] ^ 1]) + original[last][1:]
            last.write_bytes(bad)
            wrong = json.loads(json.dumps(info))
            wrong["files"][-1]["digest"] = "0" * 64
            body = json.dumps(wrong).encode()
            winner.write_bytes(hashlib.sha256(body).hexdigest().encode() + b"\n" + body)
            try:
                expect_failure(sql)
                if first.exists() or last.read_bytes() != bad or (journal / "result").exists():
                    raise RuntimeError("partially installed a mismatched recomputation")
            finally:
                winner.write_bytes(previous)
            before = len(gate.tasks)
            resumed = subprocess.run([*cmd, sql], capture_output=True, env=client, timeout=90)
            repeated = [qid for role, _, qid in gate.tasks[before:]
                        if role == "producer" and gate.requests[qid] == gate.requests[completed]]
            if (resumed.returncode or resumed.stdout != reference or len(repeated) != 1
                    or repeated[0] in (completed, waiting) or winner.read_bytes() != previous
                    or any(path.read_bytes() != value for path, value in original.items())):
                raise RuntimeError(f"failed pinned producer repair\n{resumed.stderr.decode()}")
            print("ok damaged producer repaired at elected paths, mismatched candidate refused")
            return
        answer, log = standby.communicate(timeout=90)
        if answer != reference or standby.returncode:
            raise RuntimeError(f"{kind} takeover returned different output\n{log.decode()}")
        attempts = [q for _, _, q in gate.tasks]
        if gather == "scalar" and gate.tasks[-1][1] == lost_peer:
            raise RuntimeError("missing gather task did not move to the surviving peer")
        counts = Counter(k for k, _, _ in gate.tasks)
        expected = Counter(owner=width) if gather else Counter(producer=width, owner=width)
        expected[kind] += 1
        if narrow:
            peers = {worker for role, worker, _ in gate.tasks if role == "owner"}
            if not peers <= {0, 1} or b"durable producers: 2 restored of 3" not in log:
                raise RuntimeError(f"lost logical owners during 3-to-2 takeover: {gate.tasks}\n{log.decode()}")
        if (counts != expected or len(set(attempts)) != len(attempts) or
                any(path.read_bytes() != body for path, body in saved.items())):
            raise RuntimeError(f"repeated completed work or stale attempt: {gate.tasks}")
        for role in expected:
            valid = [record(f) for f in journal.glob(f"{role}-*.winner")]
            if (sorted(m["index"] for m in valid) != list(range(width)) or
                    any(m["attempt"] == waiting or m["attempt"] not in attempts for m in valid)):
                raise RuntimeError(f"invalid {role} winner set")
        receipt = record(journal / "result")
        result = journal / f"answer-{receipt['generation']}.csv"
        if result == first_answer or result.read_bytes() != reference or receipt["query"] != qid:
            raise RuntimeError("the committed result does not belong to the new leader")
        calls = len(gate.calls)
        replay = subprocess.run([*cmd, sql], capture_output=True, env=client, timeout=90)
        if replay.returncode or replay.stdout != reference:
            raise RuntimeError(f"cached result differs\n{replay.stderr.decode()}")
        expect_failure(sql + " LIMIT 1")
        # A fresh ID isolates the mutation guard from the SQL mismatch check.
        expect_failure("CREATE TEMP TABLE disallowed AS SELECT 1", fresh=True)
        with corrupt(result):
            expect_failure(sql)
        if len(gate.calls) != calls:
            raise RuntimeError("replay or refusal contacted a worker")
        if gather == "scalar":
            # Model a crash after all scalar partials but before result install.
            # No worker can answer. The immutable partials alone must suffice.
            stop_worker(hosts[1 - lost_peer][1])
            (journal / "result").rename(journal / "previous-result")
            try:
                for fields in ({"rows": 0, "files": []}, {"rows": 2}, {"index": 1 - info["index"]}):
                    # Exercise semantic validation independently of checksums.
                    data = json.dumps(info | fields).encode()
                    winner.write_bytes(hashlib.sha256(data).hexdigest().encode() + b"\n" + data)
                    expect_failure(sql)
                    if (journal / "result").exists():
                        raise RuntimeError("published an invalid scalar partial")
            finally:
                winner.write_bytes(previous)
            offline = subprocess.run([*cmd, sql], capture_output=True, env=client, timeout=90)
            if offline.returncode or offline.stdout != reference or winner.read_bytes() != previous:
                raise RuntimeError(f"could not rebuild scalar answer without workers\n{offline.stderr.decode()}")
            if record(journal / "result")["generation"] == receipt["generation"]:
                raise RuntimeError("stale scalar result publication")
            print("ok", "invalid scalar bounds and identity refused, result rebuilt offline")
            (journal / "result").rename(journal / "reconstructed-result")
            smaller = cmd.copy()
            smaller[smaller.index(memory)] = "256"
            lower = subprocess.run([*smaller, sql], capture_output=True, env=client, timeout=90)
            if lower.returncode <= 0 or lower.stdout or (journal / "result").exists():
                raise RuntimeError("reused prior scalar checkpoints under a smaller IPC limit")
            print("ok", "a smaller IPC budget invalidates old inline task layouts")
        print("ok", gather or kind, f"leader {primary.pid} -> {standby.pid}", dict(counts),
              len(answer.splitlines()) - 1, "rows, cache replay, SQL mismatch, mutation and corrupt output checks")
        return [*cmd, sql], journal, reference
    finally:
        gate.release.set()
        for proc in (primary, standby):
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.communicate(timeout=10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp).resolve())
