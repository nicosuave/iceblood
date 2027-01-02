#!/usr/bin/env python3
"""Exercise competing CLI coordinators on two independent loopback shuffle workers.

    python3 tests/benchmark/distributed_progress.py ./iceblood
    python3 tests/benchmark/distributed_progress.py ./iceblood --case abandon --wait-for-sweep

Linux with procfs, taskset and prlimit. Each worker has its own exchange root,
engine pool and two query slots. Only the immutable input snapshot is shared.
The fast abandonment check proves progress before explicitly closing the orphan.
--wait-for-sweep instead waits for the production five-minute idle lease.
"""
import argparse
from contextlib import ExitStack, contextmanager
import http.client
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import tempfile
import threading
import time

from distributed import invoke, reap_engines, snapshot
from distributed_coordinator_loss import wait_for
from distributed_receiver_tests import await_drain
from distributed_stream import addresses, gateway, worker


CASES = ("contention", "cancel", "abandon")
CAPACITIES = ("feasible", "constrained")


class Probe:
    """Synchronize the two coordinators on successful worker HTTP replies."""

    def __init__(self, case):
        self.case = case
        self.lock = threading.Lock()
        self.held = threading.Event()
        self.resume = threading.Event()
        self.contended = threading.Event()
        self.dispatch = threading.Event()
        self.attempt = None
        self.events = {}
        self.timed_out = False

    def reply(self, owner, path, body, headers):
        if not path.startswith("/v1/shuffle/"):
            return False
        _, _, _, query, action, *args = path.split("/")
        if action in ("ready", "pull"):
            return False
        with self.lock:
            events = self.events.setdefault(query, [])
            events.append((action, owner))
            if action == "block" and args[-1] == "memory":
                events.append(("memory", owner))
            first = query == next(iter(self.events))
            if not first:
                if action != "reserve" or owner != 0 or len(self.events) != 2:
                    return False
                self.contended.set()
            elif self.case == "cancel":
                if action != "block" or owner != 0 or args[0] != "0" or self.held.is_set():
                    return False
                # Producer zero is dispatched on worker zero. Its attempt is
                # the HTTP query ID, also present on the block it just wrote.
                self.attempt = args[1]
            elif action != "buffer" or owner != 1:
                return False
            if first:
                self.held.set()
        # Keep the contender alive through the failure. Its producers may
        # start only after the cancellation or coordinator loss is observed.
        gate = self.resume if first else self.dispatch
        if not gate.wait(45):
            self.timed_out = True
        return False

    def verify(self, buffered):
        if self.timed_out or len(self.events) != 3:
            raise RuntimeError(f"gate expired or unexpected exchange count: {self.events}")
        for index, events in enumerate(self.events.values()):
            def owners(action):
                return sorted(owner for name, owner in events if name == action)

            if owners("open") != [0, 1] or owners("scratch") != [0, 1] or owners("reserve") != [0, 1]:
                raise RuntimeError(f"unexpected grant sequence: {events}")
            if index == 0 and self.case == "abandon":
                if (len(events) != 8 or any(sorted(events[2*i:2*i+2]) != [(action, 0), (action, 1)]
                                           for i, action in enumerate(("open", "scratch", "reserve", "buffer")))):
                    raise RuntimeError(f"expected an abandoned grant before dispatch: {events}")
                continue
            if owners("close") != [0, 1]:
                raise RuntimeError(f"coordinator did not close both workers: {events}")
            live = index == 2 or (index == 0 and buffered)
            if live:
                if owners("buffer") != [0, 1] or owners("release"):
                    raise RuntimeError(f"missing receiver grant: {events}")
            else:
                start = next((i for i, (name, _) in enumerate(events) if name == "begin"), -1)
                if start < 0 or sorted(events[start-2:start]) != [("release", 0), ("release", 1)]:
                    raise RuntimeError(f"sealed execution before release: {events}")
            if bool(owners("memory")) != live:
                raise RuntimeError(f"wrong block transport: {events}")
            if index == 0 and self.case == "cancel":
                continue
            if owners("seal") != [0, 0, 1, 1] or set(owners("block")) != {0, 1}:
                raise RuntimeError(f"incomplete shuffle: {events}")


def request(address, token, method, path, expected=200):
    conn = http.client.HTTPConnection(address, timeout=10)
    try:
        conn.request(method, path, headers={"Authorization": "Bearer " + token})
        response = conn.getresponse()
        body = response.read()
        if response.status != expected:
            raise RuntimeError(f"{method} {path}: {response.status} {body[:256]!r}")
        return body
    finally:
        conn.close()


@contextmanager
def coordinator(command, env, root, sql, mb):
    args = [*command, "--exchange-dir", root, "--receiver-memory-mb", str(mb), sql]
    with subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate(timeout=10)


def complete(proc, expected, buffered):
    output, log = proc.communicate(timeout=30)
    trace = log.decode(errors="replace")
    if (proc.returncode or output != expected or "distributed exchange: 2 producers," not in trace
            or "exchange pipeline: group," not in trace or "exchange stream:" not in trace
            or ("exchange receiver admission declined" in trace) == buffered
            or ("exchange receiver: group, 2 tasks," in trace) != buffered
            or ("exchange memory: group," in trace) != buffered):
        raise RuntimeError(f"coordinator {proc.pid}: wrong result or execution path (buffered={buffered})\n{trace}")


def cancel(address, token, attempt):
    path = f"/v1/query/{attempt}"
    for expected in ("running", "cancelled"):
        if expected == "cancelled":
            request(address, token, "DELETE", path, 204)
        status = json.loads(request(address, token, "GET", path))
        if status["state"] != expected:
            raise RuntimeError(f"expected producer {attempt} {expected}, got {status}")


def drain(roots, sweep=False):
    deadline = time.monotonic() + (330 if sweep else 10)
    while any(any(root.iterdir()) for root in roots):
        if time.monotonic() >= deadline:
            raise RuntimeError(f"shuffle directories did not drain: {[list(r.iterdir()) for r in roots]}")
        await_drain(roots)  # inotify, up to five seconds per wait


def exercise(command, env, targets, roots, queries, probe, buffered, sweep):
    token = env["ICEBLOOD_WORKER_TOKEN"]
    (sql, expected), (other, answer) = queries
    primary, secondary = roots[2:]
    with coordinator(command, env, primary, sql, 64) as first:
        try:
            wait_for(first, probe.held.is_set, "producer block" if probe.case == "cancel" else "second inbox")
            query, = probe.events
            with coordinator(command, env, secondary, other, 1) as second:
                wait_for(second, probe.contended.is_set, "contender reservation on worker zero")
                if probe.case == "contention":
                    # A sealed query must finish while the first still owns
                    # both grants, even if the second inbox was too large.
                    probe.dispatch.set()
                    complete(second, answer, False)
                    probe.resume.set()
                    complete(first, expected, buffered)
                else:
                    if probe.case == "cancel":
                        cancel(targets[0], token, probe.attempt)
                    else:
                        first.kill()
                    output, log = first.communicate(timeout=20)
                    if probe.case == "abandon":
                        failed = first.returncode == -signal.SIGKILL
                    else:
                        failed = first.returncode > 0 and (b"cancel" in log.lower() or log.strip() == b"iceblood: interrupted")
                    if output or not failed:
                        raise RuntimeError(f"{probe.case}: exit {first.returncode}, {len(output)} output bytes\n{log!r}")
                    probe.resume.set()
                    probe.dispatch.set()
                    complete(second, answer, False)
        finally:
            probe.resume.set()
            probe.dispatch.set()

    if probe.case == "abandon":
        # SIGKILL cannot run the coordinator's local deferred cleanup. No
        # task was dispatched, so only its empty private directory may remain.
        (primary / f"iceblood-exchange-{query}").rmdir()
        for root in roots[:2]:
            if not (root / f"iceblood-shuffle-{query}").is_dir():
                raise RuntimeError(f"missing orphan on {root}")
        if not sweep:
            for addr in targets:
                if request(addr, token, "POST", f"/v1/shuffle/{query}/close") != b"ok":
                    raise RuntimeError(f"orphan close failed on {addr}")
    drain(roots[:2], sweep and probe.case == "abandon")
    # A sealed fallback can conceal leaked capacity. Reuse the same live
    # workers and require a fresh, smaller grant and both receiver tasks.
    with coordinator(command, env, primary, sql, 1) as fresh:
        complete(fresh, expected, True)
    probe.verify(buffered)
    if any(any(root.iterdir()) for root in roots):
        raise RuntimeError(f"leaked exchange files: {[list(r.iterdir()) for r in roots]}")


def fixture(binary, env, folder):
    ddl = ["create table t (k bigint, v bigint)"]
    ddl.extend(f"insert into t select i%2000,i+{n} from range(20000) r(i)" for n in range(4))
    invoke(binary, env, ";".join(ddl), 4, folder=folder)
    queries = []
    for order in ("asc", "desc"):
        sql = f"select k,count(*),min(v),max(v) from {snapshot(folder)} group by k order by k {order} limit 100"
        answer = invoke(binary, env, sql, 4)[0].stdout.encode()
        if len(answer.splitlines()) != 101:
            raise RuntimeError("expected 100 reference groups")
        queries.append((sql, answer))
    if queries[0][1] == queries[1][1]:
        raise RuntimeError("coordinators need distinguishable answers")
    return queries


@contextmanager
def cluster(binary, host, roots, reply, slots=2, constrained=False):
    cpus = sorted(os.sched_getaffinity(0))
    with ExitStack() as stack:
        targets = addresses()
        urls = [stack.enter_context(gateway(addr, i, roots[i], cut=reply)) for i, addr in enumerate(targets)]
        for i, addr in enumerate(targets):
            # On the smaller front half the variable pool is 64,500,000
            # bytes. A 64 MiB inbox is refused after worker zero accepted.
            memory = 172 if i == 1 and constrained else None
            stack.enter_context(worker(binary, host, cpus[i % len(cpus)], addr, roots[i], urls,
                                       queries=slots, total_memory=memory))
        command = [binary, "--no-init", "--stats", "--memory", "512", "--workers", "4",
                   "--distributed", ",".join(urls), "--worker-writes", "--stream-shuffle",
                   "--pipelined", "--native-batches", "--incremental-receivers"]
        yield command, targets


def setup(binary, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    queries = fixture(binary, env, folder)
    roots = [folder / name for name in ("left", "right", "primary", "secondary")]
    for root in roots:
        root.mkdir(mode=0o700)
    return host, client, roots, queries


def check(binary, folder, cases=CASES, capacities=CAPACITIES, sweep=False):
    host, client, roots, queries = setup(binary, folder)
    for capacity in capacities:
        with cluster(binary, host, roots, lambda *args: probe.reply(*args),
                     constrained=capacity == "constrained") as (command, targets):
            for case in cases:
                probe = Probe(case)
                exercise(command, client, targets, roots, queries, probe, capacity == "feasible", sweep)
                cleanup = ("sweep" if sweep else "explicit close") if case == "abandon" else "coordinator cleanup"
                print("ok", capacity, case, "sealed contender, buffered readmission,", cleanup, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--case", choices=CASES, action="append")
    parser.add_argument("--capacity", choices=CAPACITIES, action="append")
    parser.add_argument("--wait-for-sweep", action="store_true")
    args = parser.parse_args()
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args.binary.resolve(strict=True), Path(tmp).resolve(), args.case or CASES,
              args.capacity or CAPACITIES, args.wait_for_sweep)
