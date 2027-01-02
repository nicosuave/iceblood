#!/usr/bin/env python3
"""Expire pre-decision S3 writes without losing any published or resumable write.

    python3 tests/benchmark/distributed_expiry_writes.py ./iceblood [--pyiceberg]

Uses the store clock on loopback. Only the selected S3 head ages.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import signal
import sys
import tempfile
import threading
from urllib.parse import parse_qs

from distributed import reap_engines
from distributed_cleanup import Cleanup
from distributed_coordinator_loss import wait_for
from distributed_object_store import object_store
from distributed_write_recovery import WAREHOUSE


class ExpiryWrites(Cleanup):
    def age(self, decision=False):
        head = f"{self.prefix}/iceblood-exchange-{self.id}/head"
        with self.store.lock:
            names = {r["name"] for r in json.loads(self.store.objects[head])["records"]}
            if "write-base" not in names or ("write-decision" in names) != decision or "result" in names:
                raise RuntimeError(f"unexpected write state before expiry {names}")
            self.store.modified[head] -= 8 * 86400

    def sweep(self):
        # Use an unrelated table so its ordinary committed-write sweeper
        # cannot account for reclamation of the tested query.
        self.run(uid=self.trigger, sql="CREATE TABLE t AS " + self.select, folder=WAREHOUSE + "/trigger")

    def failed_upload(self, name, create=False):
        self.setup(name, create=create)
        self.store.drop = lambda key, data: key.startswith(self.data)
        self.run(fail=True)
        self.no_commit()
        key = next(k for k in self.store.dropped if k.startswith(self.data))
        if self.deleted(key) or not self.store.owners.get(key) or not self.queued():
            raise RuntimeError("missing ownership or premature cleanup of a pending write")
        self.age()
        return key, self.store.objects[key]

    def retry_create(self):
        key, body = self.failed_upload("create", create=True)
        self.store.deny = lambda actor, method, k: method == "DELETE" and k == key
        try:
            self.sweep()
            if (self.store.objects.get(key) != body or not self.queued()
                    or not any(op.status == 403 for op in self.deleted(key))):
                raise RuntimeError(f"denied deletion did not remain retryable: {self.stderr}")
            self.run(fail="expired")
        finally:
            self.store.deny = None
        root = f"{self.prefix}/iceblood-exchange-{self.id}"
        entries = json.loads(self.store.objects[root + "/head"])["records"]
        digest = next(r["digest"] for r in entries if r["name"] == "write-base")
        record = f"{root}/records/{digest}"
        previous = self.deleted(key)
        base = self.store.objects[record]
        self.store.objects[record] = base + b" "
        try:
            self.sweep()
            if self.deleted(key) != previous or self.store.objects.get(key) != body or not self.queued():
                raise RuntimeError("corrupted write base authorized deletion")
        finally:
            self.store.objects[record] = base
        print("ok corrupted write base blocked deletion until repaired")
        self.sweep()
        if key in self.store.objects or self.queued() or not any(op.status == 204 for op in self.deleted(key)):
            raise RuntimeError("expired CTAS did not reclaim the data file and retire its marker")
        self.no_commit()
        print("ok CTAS tombstone blocked replay and retried a denied DELETE")

    def occupied(self):
        key, body = self.failed_upload("occupied", create=True)
        self.table("CREATE TABLE t (id BIGINT,k BIGINT)")
        self.sweep()
        self.run(fail="expired")
        if self.store.objects.get(key) != body or self.deleted(key):
            raise RuntimeError("expired CTAS swept a path now occupied by a different table")
        print("ok new table at expired CTAS path prevented deletion")

    def existing(self):
        key, body = self.failed_upload("insert")
        self.table("ALTER TABLE t SET ('gc.enabled'='false')")
        self.sweep()
        self.run(fail="expired")
        if self.deleted(key) or not self.queued():
            raise RuntimeError("collection ignored a disabled table")
        self.table("ALTER TABLE t SET ('gc.enabled'='true')")
        latest = f"{self.folder}/t/metadata/v3.metadata.json"
        original = self.store.objects[latest]
        doc = json.loads(original)
        doc["table-uuid"] = "11111111-2222-4333-8444-555555555555"
        self.store.objects[latest] = json.dumps(doc).encode()
        try:
            self.sweep()
            if self.store.objects.get(key) != body or self.deleted(key):
                raise RuntimeError("collection ignored the changed UUID")
        finally:
            self.store.objects[latest] = original
        self.sweep()
        if key in self.store.objects or self.queued() or self.table("SELECT count(*) FROM t").splitlines()[1] != "0":
            raise RuntimeError(f"expired INSERT did not resume cleanup: {self.stderr}")
        print("ok INSERT waited for enabled GC and original UUID, then reclaimed its orphan")

    def retained(self):
        key, body = self.failed_upload("adopted")
        self.table(f"CALL add_files('t','{key}')")
        self.table("DELETE FROM t")
        self.sweep()
        self.run(fail="expired")
        if self.store.objects.get(key) != body or self.deleted(key) or self.queued():
            raise RuntimeError("collection damaged a historical snapshot or never checked the table")
        if self.a.pyiceberg:
            self.committed = {key}
            if len(self.iceberg_rows(self.key)) != 2000:
                raise RuntimeError("incorrect historical snapshot readback")
        print("ok historical snapshot retained an adopted file after expiry")

    def decision_race(self, create=False):
        self.setup("create-race" if create else "race", create=create)
        reservation = f"{self.folder}/t/metadata/.iceblood-create/{self.id}"
        head = f"{self.prefix}/iceblood-exchange-{self.id}/head"
        paused, release = threading.Event(), threading.Event()

        def hold(key, body):
            if key == head and b'"write-decision"' in body:
                paused.set()
                release.wait(60)

        self.store.before_put = hold
        try:
            with self.coordinator() as p:
                wait_for(p, paused.is_set, "coordinator CAS binding its write decision")
                p.send_signal(signal.SIGSTOP)
                if create and self.store.objects.get(reservation) != self.id.encode():
                    raise RuntimeError("missing CTAS reservation before the decision")
                self.age()
                self.sweep()
                if create and reservation in self.store.objects:
                    raise RuntimeError("abandoned CTAS reservation survived expiry")
                if self.queued() or any(k.startswith(self.data) for k in self.store.objects):
                    raise RuntimeError("expiry did not collect the unpublished attempt")
                release.set()
                p.send_signal(signal.SIGCONT)
                out, err = p.communicate(timeout=15)
                if p.returncode <= 0 or out or b"expired" not in err:
                    raise RuntimeError(f"a fenced coordinator published after expiry {out!r} {err!r}")
        finally:
            release.set()
            self.store.before_put = None
        if not any(op.key == head and op.method == "PUT" and op.status == 412 for op in self.store.audit):
            raise RuntimeError("the in-flight write decision did not lose its CAS")
        self.no_commit()
        print("ok an in-flight write-decision lost to expiry and published no snapshot")

    def pinned_decision(self):
        self.setup("decision")
        self.store.deny = lambda actor, method, k: method == "PUT" and k == self.key
        try:
            self.run(fail=True)
            self.no_commit()
        finally:
            self.store.deny = None
        self.age(decision=True)
        files = {k for k in self.store.objects if k.startswith(self.data)}
        self.sweep()
        if len(files) != 2 or any(self.deleted(k) for k in files) or not self.queued():
            raise RuntimeError("a prepared commit lost its files")
        before = self.tasks.copy()
        self.run()
        self.verify()
        if before != self.tasks or self.selected() != files:
            raise RuntimeError("a prepared commit had to rerun its workers")
        print("ok old write-decision recovered with its original files and no recomputation")

    def multipart_expiry(self):
        self.setup("multipart", create=True)
        self.sql, _ = self.large_input()

        def deny(actor, method, key):
            # Allow creation and all parts. Deny completion and worker-side abort.
            return (actor != "coordinator" and key.startswith(self.data) and method in {"POST", "DELETE"}
                    and any(k == key for k, _ in self.store.uploads))

        self.store.deny = deny
        try:
            self.run(fail=True)
            self.no_commit()
            # Keep worker-side completion and abort disabled until the
            # collector finishes, even if another worker is still draining.
            self.check_multipart_expiry()
        finally:
            self.store.deny = None

    def check_multipart_expiry(self):
        self.age()
        # The other worker may have been cancelled while opening an upload.
        # Only a durable upload record authorizes an abort, even before part 1.
        prefix = f"{self.prefix}/iceblood-exchange-{self.id}/uploads/"
        with self.store.lock:
            recorded = {json.loads(v)["id"] for k, v in self.store.objects.items() if k.startswith(prefix)}
            uploads = {(k, uid) for k, uid in self.store.uploads if k.startswith(self.data) and uid in recorded}
            if not any(self.store.uploads[pair] for pair in uploads):
                raise RuntimeError("no abandoned multipart parts")
            key, _ = next(iter(uploads))
            sibling = key, secrets.token_hex(12)
            self.store.uploads[sibling] = {1: b"unrelated"}
            start = len(self.store.audit)

        # The second writer can still record its upload after the snapshot
        # above. Check every collector abort against the exact durable record
        # that existed at DELETE time, including such late arrivals.
        authorized = set()

        def check_abort(actor, path, params):
            if actor != "coordinator" or not path.startswith(self.data) or "uploadId" not in params:
                return
            attempt, index = path.removesuffix(".parquet").rsplit("-", 2)[1:]
            with self.store.lock:
                record = self.store.objects.get(f"{prefix}{attempt}-{index}")
                if record and json.loads(record)["id"] == params["uploadId"][0]:
                    authorized.add((path, params["uploadId"][0]))

        self.store.before_delete = check_abort
        try:
            self.sweep()
        finally:
            self.store.before_delete = None
        with self.store.lock:
            if uploads.intersection(self.store.uploads) or sibling not in self.store.uploads or self.queued():
                raise RuntimeError("expired multipart upload cleanup crossed ownership or missed an upload")
            aborted = {(op.key, parse_qs(op.query)["uploadId"][0]) for op in self.store.audit[start:]
                       if op.method == "DELETE" and op.status == 204 and op.key.startswith(self.data) and op.query}
            if not uploads <= aborted or not aborted <= authorized:
                raise RuntimeError(f"wrong multipart IDs aborted {aborted} vs {uploads}, authorized {authorized}")
        print("ok expired multipart CTAS aborted recorded IDs and preserved a same-key sibling")

    def late_put(self):
        self.setup("late", create=True)
        paused, release, finished = threading.Event(), threading.Event(), threading.Event()
        pending = []

        def hold(key, data):
            if key.startswith(self.data):
                with self.store.lock:
                    if pending:
                        return
                    pending.append(key)
                    paused.set()
                release.wait(60)

        def done(key, data):
            if key in pending:
                finished.set()

        self.store.before_put, self.store.after_put = hold, done
        try:
            with self.coordinator() as p:
                wait_for(p, paused.is_set, "worker PUT before publication")
                p.kill()
                if p.communicate(timeout=10)[0] or p.returncode != -9:
                    raise RuntimeError("coordinator emitted output before its decision")
            self.age()
            self.sweep()
            self.run(fail="expired")
            release.set()
            if not finished.wait(10):
                raise RuntimeError("late upload did not arrive")
        finally:
            release.set()
            self.store.before_put = self.store.after_put = None
        self.sweep()
        if pending[0] in self.store.objects or not any(op.status == 204 for op in self.deleted(pending[0])):
            raise RuntimeError("later sweep missed a worker PUT after expiry")
        self.no_commit()
        print("ok late worker PUT collected after coordinator SIGKILL and expiry")

    def exercise(self):
        with self.cluster():
            self.trigger = secrets.token_hex(16)
            self.retry_create()
            self.existing()
            self.retained()
            self.decision_race()
            self.decision_race(create=True)
            self.pinned_decision()
            self.multipart_expiry()
            self.occupied()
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
        ExpiryWrites(args, Path(tmp).resolve(), store, store.env(env), True).exercise()
