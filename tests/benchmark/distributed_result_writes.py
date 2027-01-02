#!/usr/bin/env python3
"""Retire successful writer results without losing table data or cleanup proofs.

    python3 tests/benchmark/distributed_result_writes.py ./iceblood [--pyiceberg]

The loopback S3 server supplies the age of each terminal journal head.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
from urllib.parse import parse_qs

from distributed import reap_engines
from distributed_cleanup import Cleanup
from distributed_coordinator_loss import wait_for
from distributed_object_store import object_store


class ResultWrites(Cleanup):
    @property
    def root(self):
        return f"{self.prefix}/iceblood-exchange-{self.id}/"

    def state(self):
        return json.loads(self.store.objects[self.root + "head"])

    def records(self):
        return {r["name"]: self.root + "records/" + r["digest"] for r in self.state()["records"]}

    def age(self):
        with self.store.lock:
            self.store.modified[self.root + "head"] -= 8 * 86400

    def sweep(self, deferred=False):
        cmd = [self.a.binary, "--workers", "2", "--memory", "256", "--cleanup-abandoned",
               "--recovery-store", self.prefix]
        r = subprocess.run(cmd, env=self.client, capture_output=True, text=True, timeout=45)
        if r.stdout or r.returncode != int(deferred):
            raise RuntimeError(f"unexpected collector outcome: {r.returncode} {r.stdout[:120]} {r.stderr}")

    def expire(self, deferred=False):
        records = self.records()
        proof = {records[n]: self.store.objects[records[n]] for n in ("write-decision", "write-base")}
        result = records["result"]
        answer = self.root + "answer-" + self.state()["generation"] + ".csv"
        if result not in self.store.objects or answer not in self.store.objects:
            raise RuntimeError("missing answer before retention elapsed")
        winners = self.selected()
        with self.store.lock:
            table = {k: v for k, v in self.store.objects.items()
                     if k.startswith(self.folder + "/t/metadata/") or k in winners}
        before = self.tasks.copy()
        self.age()
        self.sweep(deferred)
        if (not self.state()["identity"].startswith("expired/result/")
                or set(self.records().values()) != set(proof) or result in self.store.objects
                or answer in self.store.objects):
            raise RuntimeError(f"wrong retained result objects: {self.records()}")
        self.run(fail="expired")
        if (self.tasks != before or any(self.store.objects.get(k) != v or self.deleted(k)
                                       for k, v in {**table, **proof}.items())):
            raise RuntimeError("retirement lost the commit proof, damaged the table or repeated worker tasks")

    def recovered(self):
        self.setup("decision")
        self.store.deny = lambda actor, method, key: method == "PUT" and key == self.key
        try:
            self.run(fail=True)
            self.no_commit()
        finally:
            self.store.deny = None
        before = self.tasks.copy()
        state = self.state()
        if "write-decision" not in self.records() or "result" in self.records():
            raise RuntimeError("expected a write decision without publication")
        self.age()
        self.sweep()
        if self.state() != state:
            raise RuntimeError("recovery window applied to an unresolved decision")
        self.run()
        self.run()
        self.verify()
        if before != self.tasks:
            raise RuntimeError("recovering a pending decision repeated the writer tasks")
        print("ok old pending decision stayed recoverable and the committed result replayed")
        self.expire()
        self.sweep()
        self.verify()
        print("ok expired INSERT refused duplicate submission and retained all Iceberg dependencies")

    def denied_result(self, name):
        key, original = self.denied_cleanup(name)
        self.store.deny = lambda actor, method, k: method == "DELETE" and k == key
        try:
            self.expire(deferred=True)
        finally:
            self.store.deny = None
        if not self.queued() or self.store.objects.get(key) != original:
            raise RuntimeError("lost table retry marker or removed an inaccessible object")
        return key

    def damaged_proof(self):
        key = self.denied_result("damaged")
        prior = self.deleted(key)
        for name, record in self.records().items():
            body = self.store.objects[record]
            self.store.objects[record] = body + b" "
            try:
                self.sweep(deferred=True)
                if not self.queued() or self.deleted(key) != prior:
                    raise RuntimeError(f"damaged {name} authorized collection")
            finally:
                self.store.objects[record] = body
        print("ok retired write missing trustworthy decision or base deferred all orphan deletion")
        self.sweep()
        self.sweep()
        self.verify([key])
        if self.queued() or key in self.store.objects:
            raise RuntimeError("deferred upload was never collected after repairing the proof")
        print("ok denied CTAS orphan survived result expiry and was collected after repair")

    def later_append(self):
        key = self.denied_result("later")
        # Isolate the table-specific queue from general discovery.
        pending = {k: self.store.objects.pop(k) for k in list(self.store.objects)
                   if k.startswith((f"{self.prefix}/completed/", f"{self.prefix}/active/", f"{self.prefix}/expired/"))
                   and k.endswith("/" + self.id)}
        if not pending:
            raise RuntimeError("no general retry marker to isolate")
        try:
            self.run(rows=2000, uid=secrets.token_hex(16),
                     sql="INSERT INTO t " + self.select.replace("id%3<>1", "id%3=1"))
        finally:
            self.store.objects.update(pending)
        if self.queued() or key in self.store.objects or self.table("SELECT count(*) FROM t").splitlines()[1] != "6000":
            raise RuntimeError("a later commit could not process a retired result's queue")
        print("ok a later INSERT retried retired CTAS cleanup without repeating rows")

    def historical(self):
        key, original = self.denied_cleanup("adopted")
        self.table(f"CALL add_files('t','{key}')")
        self.table("DELETE FROM t")
        before = self.deleted(key)
        self.expire()
        self.sweep()
        if (self.queued() or self.store.objects.get(key) != original or self.deleted(key) != before
                or self.table("SELECT count(*) FROM t").splitlines()[1] != "0"):
            raise RuntimeError("result expiry damaged an adopted or retained snapshot")
        if self.a.pyiceberg:
            self.committed = self.selected() | {key}
            if len(self.iceberg_rows(f"{self.folder}/t/metadata/v2.metadata.json")) != 6000:
                raise RuntimeError("historical readback failed")
        print("ok retained snapshot protected adopted files after result retirement")

    def late_put(self):
        self.setup("delayed", create=True)
        held, release, done = threading.Event(), threading.Event(), threading.Event()
        delayed = []

        def hold(key, body):
            if not key.startswith(self.data):
                return
            with self.store.lock:
                if delayed:
                    return
                delayed.append(key)
                held.set()
            release.wait(60)

        def arrive(key, body):
            if key in delayed:
                done.set()

        self.store.before_put, self.store.after_put = hold, arrive
        try:
            with self.coordinator() as p:
                wait_for(p, held.is_set, "held original worker PUT")
                p.kill()
                if p.communicate(timeout=10)[0] or p.returncode != -9:
                    raise RuntimeError("original coordinator published")
            with self.cluster():
                self.run()
                self.expire()
                self.age()
                self.sweep()
                if f"{self.prefix}/expired/{self.id[:2]}/{self.id}" not in self.store.objects:
                    raise RuntimeError("retired writer marker was not archived")
                if delayed[0] in self.store.objects or self.queued():
                    raise RuntimeError("worker not held across both completion and retirement")
                release.set()
                if not done.wait(10):
                    raise RuntimeError("worker PUT did not arrive after retirement")
        finally:
            release.set()
            self.store.before_put = self.store.after_put = None
        self.sweep()
        if delayed[0] in self.store.objects or not any(op.status == 204 for op in self.deleted(delayed[0])):
            raise RuntimeError("worker upload missed after successful retirement")
        self.verify(delayed)
        print("ok archived result reclaimed an upload delivered after takeover and expiry")

    def multipart(self):
        self.setup("multipart", create=True)
        self.sql, expected = self.large_input()

        def deny(actor, method, key):
            return (key.startswith(self.data) and method in {"POST", "DELETE"}
                    and any(k == key for k, _ in self.store.uploads))

        self.store.deny = deny
        try:
            self.run(fail=True)
            self.no_commit()
        finally:
            self.store.deny = None
        with self.store.lock:
            recorded = {json.loads(body)["id"] for path, body in self.store.objects.items()
                        if path.startswith(self.root + "uploads/")}
            uploads = {(key, uid) for key, uid in self.store.uploads if key.startswith(self.data) and uid in recorded}
            if not any(self.store.uploads[pair] for pair in uploads):
                raise RuntimeError("no orphan multipart data")
            sibling = next(iter(uploads))[0], secrets.token_hex(12)
            self.store.uploads[sibling] = {1: b"innocent"}
        self.store.deny = lambda actor, method, key: method == "DELETE" and key.startswith(self.data)
        try:
            self.run(rows=1200000)
            self.expire(deferred=True)
        finally:
            self.store.deny = None
        if not self.queued() or not uploads.issubset(self.store.uploads):
            raise RuntimeError("abort permission failure lost the retry evidence")
        self.sweep()
        aborted = {(op.key, parse_qs(op.query)["uploadId"][0]) for op in self.store.audit
                   if op.method == "DELETE" and op.status == 204 and op.key.startswith(self.data) and op.query}
        if self.queued() or aborted != uploads or sibling not in self.store.uploads:
            raise RuntimeError(f"incorrect set of aborted uploads: {aborted}")
        self.check_large(expected)
        self.audit_data()
        print("ok deferred multipart abort survived result expiry and preserved the same-key sibling")

    def exercise(self):
        with self.cluster():
            self.recovered()
            self.damaged_proof()
            self.later_append()
            self.historical()
            self.multipart()
            self.late_put()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--pyiceberg", action="store_true")
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    if args.pyiceberg and Path(sys.path[0]).resolve() == Path(__file__).resolve().parent:
        sys.path.pop(0)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "ICEBERG_", "ICEBLOOD_", "OTEL_"))}
    with reap_engines(), object_store() as store, tempfile.TemporaryDirectory() as tmp:
        ResultWrites(args, Path(tmp).resolve(), store, store.env(env), True).exercise()
