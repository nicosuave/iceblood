#!/usr/bin/env python3
"""Verify automatic cleanup of distributed final data and multipart uploads.

    python3 tests/benchmark/distributed_cleanup.py ./iceblood [--pyiceberg]

Requires Linux with procfs and pidfds. Runs entirely on loopback.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading
from urllib.parse import parse_qs

from distributed import invoke, reap_engines
from distributed_coordinator_loss import wait_for
from distributed_direct_writes import DirectWrites
from distributed_object_store import etag, object_store
from distributed_worker_loss import stop_worker


class Cleanup(DirectWrites):
    def table(self, sql):
        return invoke(self.a.binary, self.env, sql, self.a.workers, folder=self.folder)[0].stdout

    def deleted(self, key):
        with self.store.lock:
            return [op for op in self.store.audit if op.method == "DELETE" and op.key == key]

    def queued(self):
        with self.store.lock:
            return any(k.startswith(f"{self.prefix}/cleanup/") and k.endswith("/" + self.id)
                       for k in self.store.objects)

    def intent_required(self):
        self.setup("deny-intent", create=True)
        prefix = f"{self.prefix}/iceblood-exchange-{self.id}/attempts/"
        self.store.deny = lambda actor, method, k: method == "PUT" and k.startswith(prefix)
        try:
            self.run(fail=True)
            self.no_commit()
            if (not any(op.status == 403 and op.key.startswith(prefix) for op in self.store.audit)
                    or any(op.key.startswith(self.data) for op in self.store.audit)):
                raise RuntimeError("final upload possible without a durable writer intent")
        finally:
            self.store.deny = None
        self.run()
        self.verify()
        print("ok denied writer intent blocked final uploads and retry recovered")

    def abandoned(self, name):
        # The writer died logically after its PUT, before the coordinator
        # could select its receipt. There is still no terminal decision.
        self.setup(name, create=True)
        self.store.drop = lambda key, body: key.startswith(self.data)
        self.run(fail=True)
        self.no_commit()
        key = next(k for k in self.store.dropped if k.startswith(self.data))
        with self.store.lock:
            if self.deleted(key) or not self.store.owners.get(key):
                raise RuntimeError("unfenced cleanup or unmarked final upload")
            return key, self.store.objects[key]

    def denied_cleanup(self, name):
        key, original = self.abandoned(name)
        self.store.deny = lambda actor, method, k: method == "DELETE" and k == key
        try:
            self.run()
            if "cleanup deferred" not in self.stderr or not any(op.status == 403 for op in self.deleted(key)):
                raise RuntimeError(f"cleanup failure was not reported after successful write: {self.stderr}")
        finally:
            self.store.deny = None
        self.verify([key])
        if self.store.objects.get(key) != original or not self.queued():
            raise RuntimeError("denied cleanup removed an object or lost its retry marker")
        return key, original

    def denied_then_offline(self):
        with self.cluster():
            key, original = self.denied_cleanup("denied-cleanup")
        # Terminal replay needs only the object store. Force continuation of
        # the cleanup listing and lose a successful DELETE acknowledgement.
        tasks = list(self.tasks)
        self.store.attempt_page_size = 1
        self.store.drop_delete = lambda k: k == key
        start = len(self.store.audit)
        try:
            self.run()
            self.run()
        finally:
            self.store.attempt_page_size = 1000
            self.store.drop_delete = None
        if not any("continuation-token=" in op.query for op in self.store.audit[start:]):
            raise RuntimeError("attempt inventory pagination was not exercised")
        removed = [op for op in self.deleted(key) if op.status == 204]
        if (not removed or any(op.match != etag(original) for op in removed)
                or self.store.dropped.count(key) != 2 or key in self.store.objects or tasks != self.tasks):
            raise RuntimeError(f"lost DELETE acknowledgement was unsafe: {removed}")
        self.verify([key])
        print("ok denied cleanup reported, paged offline replay and lost DELETE acknowledgement")

    def delete_race(self):
        key, original = self.abandoned("delete-race")
        replacement = bytes([original[0] ^ 1]) + original[1:]

        def replace(actor, path, params):
            if path == key:
                with self.store.lock:
                    self.store.put(path, replacement, None, None)

        self.store.before_delete = replace
        try:
            self.run()
        finally:
            self.store.before_delete = None
        self.run()
        self.verify([key])
        conflicts = self.deleted(key)
        if (not conflicts or any(op.status != 412 or op.match != etag(original) for op in conflicts)
                or self.store.objects.get(key) != replacement):
            raise RuntimeError(f"racing replacement not protected: {conflicts}")
        print("ok conditional DELETE lost the race and preserved the replacement")

    def foreign_owner(self):
        key, original = self.abandoned("foreign")
        # Same key, bytes and ETag. Only the ownership token distinguishes it.
        owner = secrets.token_hex(16)
        sibling = key.replace(self.id, secrets.token_hex(16))
        with self.store.lock:
            self.store.put(sibling, original, None, None, self.store.owners[key])
            self.store.put(key, original, None, None, owner)
        self.run()
        self.run()
        self.verify([key])
        for path in (key, sibling):
            if self.deleted(path) or self.store.objects.get(path) != original:
                raise RuntimeError(f"removed unowned object: {path}")
        print("ok foreign owner with identical ETag and other query's file untouched")

    def weak_store(self):
        key, original = self.abandoned("weak")
        self.store.ignore_delete_match = True
        try:
            self.run()
            if self.deleted(key) or self.store.objects.get(key) != original:
                raise RuntimeError("an endpoint ignoring DELETE preconditions received an unsafe delete")
        finally:
            self.store.ignore_delete_match = False
        self.run()
        self.verify([key])
        if key in self.store.objects:
            raise RuntimeError("cleanup did not resume on a compliant endpoint")
        print("ok unsupported conditional DELETE prevented cleanup while preserving write success")

    def uncertain_table(self):
        key, original = self.denied_cleanup("uncertain")
        before = self.deleted(key)

        def protected():
            self.run()
            if (self.deleted(key) != before or self.store.objects.get(key) != original
                    or "cleanup deferred" not in self.stderr or not self.queued()):
                raise RuntimeError("cleanup proceeded without verifying the current table")

        # Lose access to the committed manifest list during a terminal replay.
        manifest = json.loads(self.store.objects[self.key])["snapshots"][0]["manifest-list"]
        self.store.deny = lambda actor, method, k: k == manifest and method == "GET"
        try:
            protected()
            if not any(op.key == manifest and op.status == 403 for op in self.store.audit):
                raise RuntimeError("manifest-list denial was not exercised")
        finally:
            self.store.deny = None
        print("ok unreadable snapshot manifest list blocked collection")

        # Keep the original commit proof intact but change the current identity.
        self.table("ALTER TABLE t SET ('gc.enabled'='true')")
        latest = f"{self.folder}/t/metadata/v2.metadata.json"
        data = self.store.objects[latest]
        doc = json.loads(data)
        doc["table-uuid"] = "11111111-2222-4333-8444-555555555555"
        self.store.objects[latest] = json.dumps(doc).encode()
        try:
            protected()
        finally:
            self.store.objects[latest] = data
        self.run()
        if self.queued() or key in self.store.objects or self.table("SELECT count(*) FROM t").splitlines()[1] != "4000":
            raise RuntimeError("cleanup failed after restoring the original table")
        print("ok replacement table UUID blocked cleanup until the original table was restored")

    def disabled(self):
        key, original = self.denied_cleanup("disabled")
        self.table("ALTER TABLE t SET ('gc.enabled'='false')")
        before = self.deleted(key)
        self.run()
        if self.deleted(key) != before or self.store.objects.get(key) != original:
            raise RuntimeError("cleanup ignored gc.enabled=false")
        self.table("ALTER TABLE t SET ('gc.enabled'='true')")
        self.run()
        if key in self.store.objects:
            raise RuntimeError("cleanup failed to resume with gc.enabled=true")
        print("ok disabled table GC protects candidates and re-enabling resumes cleanup")

    def future_append(self):
        key, _ = self.denied_cleanup("future")
        new = "INSERT INTO t " + self.select.replace("id%3<>1", "id%3=1")
        self.run(rows=2000, uid=secrets.token_hex(16), sql=new)
        if self.queued() or key in self.store.objects or not any(op.status == 204 for op in self.deleted(key)):
            raise RuntimeError("a later append did not retry deferred cleanup")
        expected = ["id,k"] + [f"{i},{i % 5}" for i in range(6000)]
        if self.table("SELECT id,k FROM t ORDER BY 1").splitlines() != expected:
            raise RuntimeError("cleanup damaged the later or earlier append")
        print("ok later append collected an orphan left by an independent query")

    def pending(self):
        self.setup("pending")
        self.store.drop = lambda key, body: key.startswith(self.data)
        self.run(fail=True)
        self.no_commit()
        key = next(k for k in self.store.dropped if k.startswith(self.data))
        original = self.store.objects[key]
        self.run(uid=secrets.token_hex(16))
        if not self.queued() or self.deleted(key) or self.store.objects.get(key) != original:
            raise RuntimeError("commit of another query collected a pending attempt")
        if self.table("SELECT count(*) FROM t").splitlines()[1] != "4000":
            raise RuntimeError("an incomplete write leaked into the other commit")
        print("ok sweeping another query spared a nonterminal write")

    def damaged_intent(self):
        key, original = self.abandoned("intent")
        prefix = f"{self.prefix}/iceblood-exchange-{self.id}/attempts/"
        with self.store.lock:
            name = next(k for k in self.store.objects if k.startswith(prefix) and k[len(prefix):][:32] in key)
            body = self.store.objects[name]
            self.store.objects[name] = body + b" "
        self.run()
        if self.deleted(key) or self.store.objects.get(key) != original or "cleanup deferred" not in self.stderr:
            raise RuntimeError("unexpected cleanup from a damaged writer intent")
        with self.store.lock:
            self.store.objects[name] = body
        self.run()
        self.verify([key])
        if key in self.store.objects:
            raise RuntimeError("did not resume after repairing the intent")
        print("ok corrupted writer intent deferred cleanup and repair enabled replay")

    def history(self):
        key, original = self.denied_cleanup("history")
        self.table(f"CALL add_files('t','{key}')")
        if self.table("SELECT count(*) FROM t").splitlines()[1] != "6000":
            raise RuntimeError("failed to adopt the orphan in a later snapshot")
        self.table("DELETE FROM t")
        if self.table("SELECT count(*) FROM t").splitlines()[1] != "0":
            raise RuntimeError("expected an empty latest snapshot")
        before = self.deleted(key)
        self.run()
        if self.deleted(key) != before or self.store.objects.get(key) != original:
            raise RuntimeError("cleanup damaged an older retained snapshot")
        if self.a.pyiceberg:
            # The historical snapshot legitimately includes the adopted file.
            self.committed = self.selected() | {key}
            if len(self.iceberg_rows(f"{self.folder}/t/metadata/v2.metadata.json")) != 6000:
                raise RuntimeError("PyIceberg could not read the historical snapshot")
        print("ok adoption by retained historical snapshot protected a previous orphan")

    def late_upload(self):
        self.setup("late", create=True)
        delayed = []
        paused, release, done = threading.Event(), threading.Event(), threading.Event()

        def hold(key, body):
            if not key.startswith(self.data):
                return
            with self.store.lock:
                if delayed:
                    return
                delayed.append(key)
                paused.set()
            release.wait(60)

        def completed(key, body):
            if key in delayed:
                done.set()

        self.store.before_put, self.store.after_put = hold, completed
        try:
            with self.coordinator() as p:
                wait_for(p, paused.is_set, "stalled final data upload")
                p.kill()
                if p.communicate(timeout=10)[0] or p.returncode != -9:
                    raise RuntimeError("coordinator returned output before publication")
            # Replace both workers without waiting for the blocked one.
            with self.cluster():
                self.run()
                if delayed[0] in self.store.objects:
                    raise RuntimeError("old upload was not held across takeover")
                release.set()
                if not done.wait(10):
                    raise RuntimeError("late upload never arrived")
        finally:
            release.set()
            self.store.before_put = self.store.after_put = None
        self.run()
        self.verify(delayed)
        if delayed[0] in self.store.objects:
            raise RuntimeError("late upload survived terminal replay")
        print("ok replay collected a stale-generation upload arriving after takeover")

    def multipart_death(self):
        self.setup("multipart-death", create=True)
        self.sql, expected = self.large_input()
        stopped = []
        sibling = secrets.token_hex(12)

        def cut(actor, key, upload, part):
            if actor != "worker0" or part != 1 or not key.startswith(self.data) or stopped:
                return
            with self.store.lock:
                if not any(k.startswith(prefix) and upload.encode() in v for k, v in self.store.objects.items()):
                    raise RuntimeError("multipart data preceded the durable upload ID")
                self.store.uploads[key, sibling] = {1: b"other upload"}
            stopped.append((key, upload, stop_worker(self.pids[0])))

        prefix = f"{self.prefix}/iceblood-exchange-{self.id}/uploads/"
        self.store.after_part = cut
        self.store.deny = lambda actor, method, k: actor == "coordinator" and method == "DELETE" and k.startswith(self.data)
        try:
            self.run(rows=1200000)
        finally:
            self.store.after_part = self.store.deny = None
        if len(stopped) != 1:
            raise RuntimeError("worker was not killed during multipart upload")
        key, upload, death = stopped[0]
        if (key, upload) not in self.store.uploads or not any(op.status == 403 for op in self.deleted(key)):
            raise RuntimeError("did not observe denied abort of the abandoned upload")
        with self.store.lock:
            name = next(k for k, v in self.store.objects.items() if k.startswith(prefix) and upload.encode() in v)
            body = self.store.objects[name]
            self.store.objects[name] = json.dumps(dict(json.loads(body), id=sibling)).encode()
        before = self.deleted(key)
        self.run(rows=1200000)
        if self.deleted(key) != before or "cleanup deferred" not in self.stderr:
            raise RuntimeError("a corrupted upload id was accepted")
        with self.store.lock:
            self.store.objects[name] = body
        self.run(rows=1200000)
        self.run(rows=1200000)
        self.check_large(expected)
        self.audit_data()
        requests = self.deleted(key)
        if ((key, upload) in self.store.uploads or (key, sibling) not in self.store.uploads
                or not any(op.status == 204 for op in requests)
                or any(parse_qs(op.query) != {"uploadId": [upload]} for op in requests)):
            raise RuntimeError(f"failed to abort only the recorded upload: {requests}")
        print("ok worker SIGKILL after first part", death, "denied abort retried, sibling upload untouched")

    def exercise_cleanup(self):
        self.denied_then_offline()
        with self.cluster():
            self.intent_required()
            self.delete_race()
            self.foreign_owner()
            self.weak_store()
            self.uncertain_table()
            self.disabled()
            self.future_append()
            self.pending()
            self.damaged_intent()
            self.history()
            self.multipart_death()
        with self.cluster():
            self.late_upload()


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
        Cleanup(args, Path(tmp).resolve(), store, store.env(env), True).exercise_cleanup()
