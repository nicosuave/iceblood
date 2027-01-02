#!/usr/bin/env python3
"""Kill, pause and replace coordinators while other queries collect old S3 exchanges.

    python3 tests/benchmark/distributed_expiry.py ./iceblood

The loopback S3 double supplies Date and Last-Modified. Moving a stored object's
timestamp avoids long sleeps. The heartbeat and stalled leader tests use real time.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import signal
import tempfile
import threading
import time
from urllib.parse import parse_qs

from distributed import invoke, reap_engines
from distributed_coordinator_loss import wait_for
from distributed_object_recovery import Query, names, storage
from distributed_object_store import etag


def policy(ms):
    return ["--abandon-after-ms", str(ms)]


def expired(body):
    return json.loads(body)["identity"].startswith("expired/")


class Exchange(Query):
    def files(self):
        with self.store.lock:
            return {k: v for k, v in self.store.objects.items() if k.startswith(self.root + "/")}

    def age(self, seconds=10):
        with self.store.lock:
            self.store.modified[self.head] -= seconds

    def run(self, **kwargs):
        with self.coordinator(**kwargs) as proc:
            return self.finish(proc)

    def refuse(self):
        before = self.files()
        tasks = list(self.calls)
        with self.coordinator() as proc:
            log = self.finish(proc, fail=True)
        if "expired" not in log.lower() or self.calls != tasks or before != self.files():
            raise RuntimeError(f"an expired ID could be reused: {log}")

    def crash(self, ms=1000, lease=1000, extra=()):
        self.pause = "owner", 2
        args = [] if ms is None else policy(ms)
        with self.workers(), self.coordinator(extra=[*args, *extra], lease=lease) as leader:
            wait_for(leader, self.held.is_set, "second owner")
            wait_for(leader, lambda: any(n.startswith("owner-") for n in names(self.files()[self.head])),
                     "first owner checkpoint")
            leader.kill()
            out, err = leader.communicate(timeout=10)
            if out or leader.returncode != -signal.SIGKILL:
                raise RuntimeError(f"unexpected output after crash: {out[:100]!r} {err.decode()}")
        files = self.files()
        if not all(any(k.endswith(suffix) for k in files) for suffix in [".parquet", ".arrow", "/inventory"]):
            raise RuntimeError("incomplete exchange fixture")
        self.pause = None
        return files

    def collected(self, keep=None):
        files = self.files()
        if not expired(files.pop(self.head)) or files != (keep or {}):
            raise RuntimeError(f"unexpected remaining keys for {self.uid}: {list(files)}")
        if any(op.method == "DELETE" and op.key == self.head for op in self.store.audit):
            raise RuntimeError("deleted the permanent fence")


def registration(q):
    marker = f"{q.prefix}/active/{q.uid}"
    store = q.store
    with q.workers():
        with q.coordinator(extra=policy(999)) as proc:
            q.finish(proc, fail=True)
        if q.files() or q.calls:
            raise RuntimeError("invalid grace period reached the store or workers")
        store.deny = lambda actor, method, key: method == "PUT" and key == marker
        try:
            with q.coordinator(extra=policy(1000)) as proc:
                q.finish(proc, fail=True)
            if (q.head in q.files() or q.calls
                    or not any(op.key == marker and op.status == 403 for op in store.audit)):
                raise RuntimeError("ran unregistered work despite a denied marker")
        finally:
            store.deny = None
        q.run(extra=policy(1000))
    q.replay()
    print("ok invalid retention rejected and denied registration blocked dispatch until retry")


def active(q, sweep):
    q.pause = "owner", 2
    with q.workers(), q.coordinator(extra=[*policy(1000), "--result-retention-ms", "0"]) as leader:
        wait_for(leader, q.held.is_set, "paused worker")
        first = json.loads(q.files()[q.head])
        try:
            time.sleep(2.3)
            sweep.run()
            current = json.loads(q.files()[q.head])
            if (current["revision"] <= first["revision"] or current["generation"] != first["generation"]
                    or any(op.method == "DELETE" and op.key.startswith(q.root + "/p") for op in q.store.audit)):
                raise RuntimeError("sweep interrupted a heartbeating leader")
        finally:
            q.release.set()
        q.finish(leader)
    q.age(365 * 86400)
    # Simulate a creator that registered after completion and then lost the
    # initial create race. The published answer must pin this very old head.
    marker = f"{q.prefix}/active/{q.uid}"
    with q.store.lock:
        q.store.put(marker, q.uid.encode(), None, "*")
    sweep.run()
    if marker in q.store.objects:
        raise RuntimeError("did not retire a completed query's registration")
    q.replay()
    q.check_calls(producer=2, owner=2)
    print("ok heartbeats protect long-running work and old completed results replay offline")


def retention(query, sweep):
    for ms, lease, age in [(None, 1000, 60), (0, 1000, 365 * 86400), (1000, 60000, 10), (60000, 1000, 10)]:
        q = query()
        original = q.crash(ms, lease)
        q.age(age)
        sweep.run(extra=policy(1000))
        if original != q.files():
            raise RuntimeError(f"sweeper shortened the owner's policy: {ms}, {lease}, {age}")
    with q.workers():
        log = q.run()
        if "durable producers: 2 restored of 2" not in log or "durable owners: 1 restored of 2" not in log:
            raise RuntimeError(f"failed to restore checkpoints during retention: {log}")
    q.replay()
    print("ok default grace, opt-out, incumbent lease floor and resume during longer retention")


def corrupt(q, sweep):
    store = q.store
    original = q.crash()
    body = original[q.head]
    with store.lock:
        modified = store.modified.pop(q.head)
    sweep.run()
    if q.files() != original:
        raise RuntimeError("cleanup without Last-Modified")
    with store.lock:
        store.modified[q.head] = modified - 10
        store.objects[q.head] = body.replace(b'"seal":"', b'"seal":"bad')
    damaged = q.files()
    sweep.run()
    if damaged == original or damaged != q.files():
        raise RuntimeError("corrupt journal authorized cleanup")
    with store.lock:
        store.objects[q.head] = body
    sweep.run()
    q.collected()
    print("ok absent modification time and damaged journal defer expiry until repair")


def unsupported_delete(q, sweep):
    store = q.store
    original = q.crash()
    q.age()
    store.ignore_delete_match = True
    try:
        sweep.run()
        if any(op.method == "DELETE" and op.key in original for op in store.audit):
            raise RuntimeError("deleted exchange data on a store ignoring DELETE preconditions")
    finally:
        store.ignore_delete_match = False
    sweep.run()
    q.collected()
    print("ok unsupported conditional DELETE deferred exchange cleanup")


def recovery_race(q, sweep):
    store = q.store
    original = q.crash()
    q.age()
    sent, deliver = threading.Event(), threading.Event()

    def hold(key, body):
        if key == q.head and expired(body):
            sent.set()
            deliver.wait(60)

    store.before_put = hold
    with q.workers(), sweep.coordinator() as cleaner:
        try:
            wait_for(cleaner, sent.is_set, "expiry CAS before takeover")
            q.run()
            q.check_head()
        finally:
            store.before_put = None
            deliver.set()
        sweep.finish(cleaner)
    if not any(op.key == q.head and op.status == 412 and op.match == etag(original[q.head]) for op in store.audit):
        raise RuntimeError("stale collector did not lose the CAS to recovery")
    q.replay()
    print("ok a recovered leader won the race against a stale expiry request")


def stalled(q, sweep):
    store = q.store
    sent, deliver = threading.Event(), threading.Event()

    def hold(key, body):
        if key == q.head and not sent.is_set() and "result" in names(body):
            sent.set()
            deliver.wait(60)

    store.before_put = hold
    with q.workers(), q.coordinator(extra=policy(1000)) as leader:
        try:
            wait_for(leader, sent.is_set, "result publication on the wire")
            if not any(k.endswith(".csv") for k in q.files()):
                raise RuntimeError("missing uncommitted answer")
            os.kill(leader.pid, signal.SIGSTOP)
            wait_for(leader, lambda: time.time() - store.modified[q.head] >= 2.1, "two idle seconds")
            sweep.run()
            q.collected()
            fence = q.files()[q.head]
            offset = len(store.audit)
            deliver.set()
            os.kill(leader.pid, signal.SIGCONT)
            q.finish(leader, fail=True)
            if q.files()[q.head] != fence or not any(
                    op.key == q.head and op.status == 412 and op.match for op in store.audit[offset:]):
                raise RuntimeError("an on-wire stale publication was not fenced")
            q.refuse()
        finally:
            deliver.set()
            store.before_put = None
    print("ok lease expiry removed the uncommitted answer and fenced its on-wire CAS and ID reuse")


def late_worker(q, sweep):
    store = q.store
    delayed = []
    sent, deliver = threading.Event(), threading.Event()

    def hold(key, body):
        with store.lock:
            if delayed or not key.startswith(q.root + "/p") or not key.endswith(".parquet"):
                return
            delayed.append(key)
        sent.set()
        deliver.wait(60)

    store.before_put = hold
    with q.workers(), q.coordinator(extra=policy(1000)) as leader:
        try:
            wait_for(leader, sent.is_set, "worker PUT")
            os.kill(leader.pid, signal.SIGSTOP)
            wait_for(leader, lambda: time.time() - store.modified[q.head] >= 2.1, "two idle seconds")
            sweep.run()
            q.collected()
            deliver.set()
            wait_for(leader, lambda: delayed[0] in q.files(), "late PUT accepted after collection")
            leader.kill()
            leader.communicate(timeout=10)
        finally:
            deliver.set()
            store.before_put = None
    sweep.run()
    q.collected()
    q.refuse()
    print("ok second sweep reclaimed a real worker PUT delivered after the first sweep")
    active = f"{q.prefix}/active/{q.uid}"
    archived = f"{q.prefix}/expired/{q.uid[:2]}/{q.uid}"
    q.age(2 * 86400)
    store.deny = lambda actor, method, key: method == "PUT" and key == archived
    try:
        sweep.run()
        if (active not in store.objects or archived in store.objects
                or not any(op.key == archived and op.status == 403 for op in store.audit)):
            raise RuntimeError("archival failure lost the retry marker")
    finally:
        store.deny = None
    sweep.run()
    if active in store.objects or store.objects.get(archived) != q.uid.encode():
        raise RuntimeError("did not move a clean old tombstone into its shard")
    q.refuse()
    print("ok denied archive kept the active marker until the shard write succeeded")


def interrupted(q, sweep):
    store = q.store
    original = q.crash()
    q.age()
    run = next(k for k in original if k.endswith(".parquet"))
    # An unrecognized object within the query and a near-match outside it.
    keep = {run + ".bak": b"not a run", q.root + "/answer-xyz.csv": b"foreign"}
    sibling = run.replace(q.root, q.root + "-other")
    with store.lock:
        store.objects.update(keep)
        store.objects[sibling] = b"unrelated"
        store.put(run + ".claim", b"\x01", None, "*")
    store.page_size = 2
    store.drop = lambda k, body: k == q.head and expired(body)
    store.deny = lambda actor, method, key: method == "DELETE" and key == run
    try:
        sweep.run()
        if (q.head not in store.dropped or not expired(q.files()[q.head]) or q.files().get(run) != original[run]
                or not any(op.key == run and op.status == 403 for op in store.audit)):
            raise RuntimeError("lost expiry acknowledgement or denied deletion was not exercised")
        q.refuse()
        store.deny = None
        store.drop_delete = lambda key: key == run
        sweep.run()
        sweep.run()
        q.collected(keep)
        if run not in store.dropped:
            raise RuntimeError("no ambiguous DELETE")
        if (store.objects.get(sibling) != b"unrelated" or not any(
                "continuation-token" in parse_qs(op.query) and q.uid in parse_qs(op.query).get("prefix", [""])[0]
                for op in store.audit if op.method == "GET")):
            raise RuntimeError("missing paged listing or damaged neighboring prefix")
        q.refuse()
    finally:
        store.deny = store.drop = store.drop_delete = None
        store.page_size = 1000
    print("ok lost CAS response, denied DELETE, lost DELETE reply, paged retry and prefix isolation")


def check(a, directory):
    with storage(False) as (env, store):
        root = "s3://bucket/suite-" + secrets.token_hex(8)
        invoke(a.binary, env, """CREATE TABLE t(k BIGINT);
            INSERT INTO t SELECT i%6000 FROM range(0,12000) t(i);
            INSERT INTO t SELECT i%6000 FROM range(12000,24000) t(i)""", a.workers, folder=root + "/input")
        sql = f"SELECT k,count(*) n FROM '{root}/input/t/metadata/v3.metadata.json' GROUP BY k ORDER BY k"

        def query():
            return Exchange(a, directory, store, env, root + "/exchange", sql)

        sweep = query()
        # The held CAS comes after stdout. Keep the replay below pipe capacity.
        sweep.prepare(sql.replace("GROUP BY", "WHERE k < 3 GROUP BY"))
        with sweep.workers():
            sweep.run()
        registration(query())
        active(query(), sweep)
        retention(query, sweep)
        corrupt(query(), sweep)
        unsupported_delete(query(), sweep)
        recovery_race(query(), sweep)
        stalled(query(), sweep)
        late_worker(query(), sweep)
        # With two keys per page a random foreground sample can miss a
        # marker in the larger suite. Keep both active IDs on one page
        # while still forcing pagination within the abandoned exchange.
        small = root + "/paged"
        collector = Exchange(a, directory, store, env, small, sql)
        collector.prepare(sweep.sql)
        with collector.workers():
            collector.run()
        interrupted(Exchange(a, directory, store, env, small, sql), collector)
        sweep.replay()
        if any(op.method == "DELETE" and op.key.startswith(root + "/input/") for op in store.audit):
            raise RuntimeError("collector touched source data")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    args.lease_ms = 1000
    args.temp_only = True
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        check(args, Path(folder).resolve())
