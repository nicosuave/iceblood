#!/usr/bin/env python3
"""Restart interrupted eight-way exchanges on four reordered workers.

    python3 tests/benchmark/distributed_rescale.py ./iceblood

Runs on Linux with a shared directory and a loopback S3 server.
"""
import argparse
from collections import Counter, namedtuple
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import tempfile
import threading

from distributed import invoke, reap_engines, server, snapshot
from distributed_coordinator_loss import record, wait_for
from distributed_object_store import object_store
from distributed_stream import MARKER, gateway


Call = namedtuple("Call", "role peer attempt body")
SURVIVORS = (3, 2, 1, 0)
PREFIX = "s3://bucket/exchange"


class Trial:
    def __init__(self, a, folder, store, client, sql, expected, role):
        self.folder, self.store, self.client = folder, store, client
        self.sql, self.expected, self.role = sql, expected, role
        self.uid = secrets.token_hex(16)
        self.root = f"{PREFIX if store else folder}/iceblood-exchange-{self.uid}"
        self.args = [a.binary, "--no-init", "--stats", "--workers", str(a.workers), "--memory", "512",
                     "--worker-writes", "--typed-fragments", "--durable-id", self.uid]
        if store:
            self.args.extend(["--recovery-store", PREFIX, "--lease-ms", "1500"])
        self.urls = []
        self.calls = []
        self.records = {}
        self.held = threading.Event()
        self.release = threading.Event()

    def observe(self, peer, path, body, headers):
        if path == "/v1/query":
            role = "producer" if body.startswith(MARKER) else "owner"
            self.calls.append(Call(role, peer, headers["Iceblood-Query-Id"], body))
            if peer == 7 and role == self.role:
                self.held.set()
                self.release.wait(60)
        return False

    def winners(self):
        if not self.store:
            return [record(p) for p in Path(self.root).glob("*.winner")]
        with self.store.lock:
            # Result publication compacts the head. Inspect the final active
            # revision to check the exact bindings that preceded publication.
            for key, body in reversed(self.store.heads):
                if key != self.root + "/head":
                    continue
                refs = json.loads(body).get("records", [])
                if not any(r["name"] == "result" for r in refs):
                    return [json.loads(self.records[r["digest"]])
                            for r in refs if r["name"].endswith(".winner")]
        return []

    @contextmanager
    def coordinator(self, peers, sql):
        with tempfile.TemporaryDirectory(dir=self.folder) as scratch:
            urls = ",".join(self.urls[i] for i in peers)
            cmd = [*self.args, "--exchange-dir", scratch if self.store else self.folder, "--distributed", urls, sql]
            proc = subprocess.Popen(cmd, env=dict(self.client, TMPDIR=scratch),
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                yield proc
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate(timeout=10)

    def interrupt(self):
        count = 8 if self.role == "producer" else 16
        try:
            with self.coordinator(range(8), self.sql) as leader:
                wait_for(leader, self.held.is_set, f"worker 7 {self.role} response")
                wait_for(leader, lambda: len(self.winners()) == count - 1, f"{count - 1} committed tasks")
                leader.kill()
                out, _ = leader.communicate(timeout=10)
                if out or leader.returncode != -signal.SIGKILL:
                    raise RuntimeError("interrupted leader published output or escaped the barrier")
        finally:
            self.release.set()
        self.saved = self.winners()
        self.lost, = (c for c in self.calls if c.peer == 7 and c.role == self.role)
        committed = {(w["key"].split("-")[0], w["index"], w["attempt"]) for w in self.saved}
        attempts = {(c.role, c.peer, c.attempt) for c in self.calls if c != self.lost}
        if len(self.calls) != count or len(committed) != count - 1 or committed != attempts:
            raise RuntimeError(f"unexpected {self.role} checkpoint set: {committed}")

    def run(self, *, changed=False):
        before = len(self.calls)
        with self.coordinator(SURVIVORS, self.sql + " LIMIT 1" if changed else self.sql) as proc:
            out, err = proc.communicate(timeout=90)
        log = err.decode()
        if changed:
            if (proc.returncode <= 0 or out or "durable query request mismatch" not in log
                    or len(self.calls) != before):
                raise RuntimeError(f"changed SQL was not rejected before dispatch\n{log}")
        elif proc.returncode or out != self.expected:
            raise RuntimeError(f"{self.role} recovery differed from local execution\n{log}")
        return log

    def resume(self):
        self.run(changed=True)
        at = len(self.calls)
        log = self.run()
        new = self.calls[at:]
        expected = Counter(producer=1, owner=8) if self.role == "producer" else Counter(owner=1)
        if (Counter(c.role for c in new) != expected or new[0].body != self.lost.body
                or any(c.peer not in SURVIVORS for c in new)
                or len({c.attempt for c in self.calls}) != len(self.calls)):
            raise RuntimeError(f"expected only missing tasks after {self.role} loss, got {[(c.role, c.peer) for c in new]}")
        for role in ("producer", "owner"):
            if f"durable {role}s: {8 - expected[role]} restored of 8" not in log:
                raise RuntimeError(f"wrong restored {role} count\n{log}")
        final = self.winners()
        if (len(final) != 16 or any(w not in final for w in self.saved)
                or {w["attempt"] for w in final} != {c.attempt for c in self.calls if c != self.lost}):
            raise RuntimeError("replaced a committed winner or accepted the interrupted attempt")

    def offline(self):
        if "durable result: already committed" not in self.run():
            raise RuntimeError("offline replay did not use the committed result")
        self.run(changed=True)
        print("ok", "S3" if self.store else "shared", self.role, "8 -> 4, restored",
              len(self.saved), "tasks, offline replay and SQL mismatch")


def check(a, folder, env, store=None):
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    ddl = ["CREATE TABLE t(k BIGINT,v BIGINT)"]
    for i in range(8):
        ddl.append(f"INSERT INTO t SELECT i%6000,i FROM range({i * 6000},{(i + 1) * 6000}) t(i)")
    invoke(a.binary, env, ";".join(ddl), a.workers, folder="s3://bucket/input" if store else folder)
    table = "'s3://bucket/input/t/metadata/v9.metadata.json'" if store else snapshot(folder)
    sql = f"SELECT k,count(*) n,sum(v) total FROM {table} GROUP BY k ORDER BY k"
    expected = invoke(a.binary, env, sql, a.workers)[0].stdout.encode()
    if len(expected.splitlines()) != 6001:
        raise RuntimeError("expected 6000 groups")
    trials = [Trial(a, folder, store, client, sql, expected, role) for role in ("producer", "owner")]
    if store:
        # Foreground cleanup can delete the immutable task records immediately
        # after the result CAS. Keep copies only for checking the head history.
        def archive(key, body):
            with store.lock:
                for trial in trials:
                    if key.startswith(trial.root + "/records/"):
                        trial.records[key.rsplit("/", 1)[1]] = body
        store.after_put = archive

    with ExitStack() as survivors:
        with ExitStack() as departing:
            for i in range(8):
                stack = survivors if i in SURVIVORS else departing
                root = folder
                if store:
                    root = folder / str(i)
                    root.mkdir(mode=0o700)
                extra = ["--exchange-root", root]
                if store:
                    extra.extend(["--recovery-store", PREFIX])
                url, _ = stack.enter_context(server(a, host, extra=extra))
                for trial in trials:
                    trial.urls.append(stack.enter_context(gateway(url.removeprefix("http://"), i, root, cut=trial.observe)))
            for trial in trials:
                trial.interrupt()
        for trial in trials:
            trial.resume()
    for trial in trials:
        trial.offline()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 2
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "ICEBERG_", "ICEBLOOD_", "OTEL_"))}
    with reap_engines(), tempfile.TemporaryDirectory() as d:
        check(args, Path(d).resolve(), clean)
        with object_store() as backend:
            check(args, Path(d).resolve(), backend.env(clean), backend)
