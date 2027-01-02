#!/usr/bin/env python3
"""Check automatic reclamation and expiry of completed durable S3 reads.

    python3 tests/benchmark/distributed_results.py ./iceblood [--previous OLD_BINARY]

Real coordinators and workers run on loopback. Only the store's modification
time is advanced. An optional previous release supplies an actual legacy journal.
"""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import signal
import subprocess
import tempfile
import threading

from distributed import invoke, reap_engines
from distributed_coordinator_loss import wait_for
from distributed_expiry import Exchange, expired, names, policy, storage
from distributed_object_store import etag


DAY = 86400


def retention(ms):
    return ["--result-retention-ms", str(ms)]


class Result(Exchange):
    def sweep_cmd(self):
        return [self.a.binary, "--workers", "2", "--memory", "256", "--cleanup-abandoned",
                "--recovery-store", self.prefix]

    def sweep(self, code=0):
        r = subprocess.run(self.sweep_cmd(), env=self.client, capture_output=True, timeout=45)
        if r.returncode != code or r.stdout:
            raise RuntimeError(f"sweep returned {r.returncode}, expected {code}: {r.stderr!r}")

    def complete(self, ms=60000, extra=()):
        opts = [] if ms is None else retention(ms)
        with self.workers():
            self.run(extra=[*opts, *extra])
        self.check_calls(producer=2, owner=2)

    def retained(self, extra=()):
        files = self.files()
        head = json.loads(files[self.head])
        refs = {r["name"]: r["digest"] for r in head["records"]}
        if refs.keys() != {"result"}:
            raise RuntimeError(f"expected only the committed result, found {refs.keys()}")
        descriptor = self.root + "/records/" + refs["result"]
        record = json.loads(files[descriptor])
        answer = f"{self.root}/answer-{head['generation']}.csv"
        if (hashlib.sha256(files[descriptor]).hexdigest() != refs["result"]
                or record["query"] != self.uid or record["generation"] != head["generation"]
                or files[answer] != self.expected or record["bytes"] != len(self.expected)
                or record["digest"] != hashlib.sha256(self.expected).hexdigest()):
            raise RuntimeError("committed result or digest changed")
        keep = {self.head, descriptor, answer, *extra}
        if len(self.expected) > 8 * 1024 * 1024:
            keep.add(answer + ".claim")
        if files.keys() != keep:
            raise RuntimeError(f"unexpected exchange keys: {files.keys() ^ keep}")
        return answer

    def gone(self, keep=None):
        self.collected(keep)
        if not json.loads(self.files()[self.head])["identity"].startswith("expired/result/"):
            raise RuntimeError("lost the permanent result fence")
        self.refuse()


def automatic(q):
    with q.workers():
        with q.coordinator(extra=retention(999)) as rejected:
            q.finish(rejected, fail=True)
        if q.files() or q.calls:
            raise RuntimeError("invalid result retention dispatched work")
        q.run()
    answer = q.retained()
    traffic = [op for op in q.store.audit if op.key.startswith(q.root + "/")]
    q.check_calls(producer=2, owner=2)
    published = max(i for i, op in enumerate(traffic) if op.method == "PUT" and op.key == q.head and op.status == 200)
    if not any(op.method == "PUT" and op.key == answer and op.status == 200 for op in traffic[:published]):
        raise RuntimeError("publication lacked a durable answer")
    for suffix in (".parquet", ".arrow", "/inventory"):
        puts = {op.key for op in traffic if op.method == "PUT" and op.key.endswith(suffix)}
        drops = [(i, op) for i, op in enumerate(traffic) if op.method == "DELETE" and op.key in puts]
        if not puts or {op.key for _, op in drops} != puts or any(i <= published or not op.match for i, op in drops):
            raise RuntimeError(f"missing conditional cleanup of {suffix}")
    print("ok invalid window blocked dispatch, result published and exchange objects collected")
    q.age(6 * DAY)
    original = q.files()
    timestamp = q.store.modified[q.head]
    q.run(extra=retention(1000))
    if q.store.modified[q.head] != timestamp or q.files() != original:
        raise RuntimeError("replay extended or changed the original retention")
    q.age(DAY + 10)
    trigger = Result(q.a, q.folder, q.store, q.client, q.prefix, q.sql)
    trigger.complete()
    q.gone()
    trigger.replay()
    print("ok default seven days measured from completion, later query pruned the answer")


def policy_binding(q, pinned):
    pinned.complete(0)
    pinned.age(365 * DAY)
    pinned.sweep()
    pinned.run(extra=retention(1000))
    pinned.retained()
    print("ok indefinite result survived a year of simulated inactivity")
    q.crash(ms=0, extra=retention(1000))
    with q.workers():
        log = q.run(extra=retention(0))
    if "durable owners: 1 restored of 2" not in log:
        raise RuntimeError("takeover did not restore prior work")
    q.retained()
    q.age()
    with q.coordinator(extra=retention(0)) as proc:
        if "expired" not in q.finish(proc, fail=True).lower():
            raise RuntimeError("takeover changed the owner's result policy")
    q.sweep()
    q.gone()
    print("ok pinned pending query still expires its answer, takeover and replay cannot extend retention")


def interrupted(q):
    store = q.store
    marker = f"{q.prefix}/completed/{q.uid}"
    active = f"{q.prefix}/active/{q.uid}"
    committed, release = threading.Event(), threading.Event()

    def hold(key, body):
        if key == q.head and "result" in names(body):
            committed.set()
            release.wait(45)

    store.after_put = hold
    try:
        with q.workers(), q.coordinator(extra=[*policy(0), *retention(60000)]) as proc:
            wait_for(proc, committed.is_set, "durable terminal PUT before acknowledgement")
            proc.kill()
            out, _ = proc.communicate(timeout=10)
            if out or proc.returncode != -signal.SIGKILL:
                raise RuntimeError("coordinator returned before acknowledgement")
    finally:
        store.after_put = None
        release.set()
    if not any(k.endswith(".arrow") for k in q.files()) or not ({marker, active} & store.objects.keys()):
        raise RuntimeError("completion was not indexed across coordinator death")
    q.sweep()
    q.retained()
    q.replay()
    print("ok scheduler reclaimed intermediates after coordinator SIGKILL before terminal acknowledgement")


def denied(q):
    store = q.store
    marker = f"{q.prefix}/completed/{q.uid}"
    active = f"{q.prefix}/active/{q.uid}"
    store.deny = lambda actor, method, key: key == marker and method == "PUT"
    try:
        q.complete()
        if active not in store.objects or marker in store.objects:
            raise RuntimeError("lost active marker when completed marker could not be written")
    finally:
        store.deny = None
    q.sweep()
    if active in store.objects or marker not in store.objects:
        raise RuntimeError("did not complete marker handoff")
    answer = q.retained()
    print("ok denied completed marker kept active registration until handoff succeeded")
    keep = {answer + ".bak": b"unrelated"}
    with store.lock:
        store.objects.update(keep)
    q.age(90)
    store.drop = lambda key, body: key == q.head and expired(body)
    store.deny = lambda actor, method, key: key == answer and method == "DELETE"
    try:
        q.sweep(code=1)
        if (q.head not in store.dropped or q.files().get(answer) != q.expected
                or not any(op.key == answer and op.status == 403 for op in store.audit)):
            raise RuntimeError("lost acknowledgement or denied delete not exercised")
        q.refuse()
    finally:
        store.drop = store.deny = None
    store.drop_delete = lambda key: key == answer
    try:
        # The lost response may be reconciled immediately or on the next pass.
        r = subprocess.run(q.sweep_cmd(), env=q.client, capture_output=True, timeout=30)
        if r.returncode not in (0, 1) or answer not in store.dropped:
            raise RuntimeError("missing ambiguous DELETE")
        q.sweep()
        q.gone(keep)
    finally:
        store.drop_delete = None
    print("ok lost tombstone reply, denied answer deletion, lost DELETE reply and restart")
    q.age(2 * DAY)
    q.sweep()
    archived = f"{q.prefix}/expired/{q.uid[:2]}/{q.uid}"
    if marker in store.objects or store.objects.get(archived) != q.uid.encode():
        raise RuntimeError("did not archive expired result")
    with store.lock:
        store.put(answer, q.expected, None, "*")
    q.sweep()
    q.gone(keep)
    print("ok archived tombstone reclaimed a delayed CSV without reopening the ID")


def damaged(q):
    store = q.store
    q.complete()
    q.age(90)
    store.omit_date = q.head
    try:
        q.sweep(code=1)
        with q.coordinator() as proc:
            if "cannot verify" not in q.finish(proc, fail=True):
                raise RuntimeError("a missing Date did not block hard-cutoff replay")
        q.retained()
    finally:
        store.omit_date = None
    descriptor = next(k for k in q.files() if "/records/" in k)
    for path in [descriptor, q.head]:
        original = store.objects[path]
        with store.lock:
            store.objects[path] = original + b" " if path == descriptor else original.replace(b'"seal":"', b'"seal":"X')
        damaged = q.files()
        try:
            q.sweep(code=1)
            if q.files() != damaged:
                raise RuntimeError("cleanup despite corrupt authority")
        finally:
            store.objects[path] = original
    q.sweep()
    q.gone()
    print("ok missing Date and corrupted result descriptor or head deferred expiry until repaired")


def unsupported(q):
    store = q.store
    store.ignore_delete_match = True
    try:
        q.complete()
        if not any(k.endswith(".parquet") for k in q.files()):
            raise RuntimeError("store without conditional DELETE removed intermediate data")
        q.replay()
    finally:
        store.ignore_delete_match = False
    store.page_size = 2
    try:
        q.sweep()
    finally:
        store.page_size = 1000
    q.retained()
    if not any("continuation-token" in op.query and q.uid in op.query for op in store.audit):
        raise RuntimeError("cleanup did not page through the inventory")
    q.replay()
    print("ok unsupported conditional DELETE preserved successful result and a paged retry reclaimed exchange")


def unsafe_store(q):
    q.complete()
    answer = q.retained()
    original = q.files()
    q.age(90)
    for flag in ["ignore_match", "ignore_create"]:
        setattr(q.store, flag, True)
        try:
            q.sweep(code=1)
            if not original.items() <= q.files().items():
                raise RuntimeError(f"collection on an unsafe store: {flag}")
        finally:
            setattr(q.store, flag, False)
    print("ok ignored conditional PUTs left the result head and bytes unchanged")

    def replace(actor, key, params):
        if key == answer:
            with q.store.lock:
                q.store.put(key, b"replacement", None, None)

    q.store.before_delete = replace
    try:
        q.sweep(code=1)
        if (q.files()[answer] != b"replacement" or not any(
                op.key == answer and op.method == "DELETE" and op.match == etag(q.expected) and op.status == 412
                for op in q.store.audit)):
            raise RuntimeError("result deletion ignored a changed validator")
    finally:
        q.store.before_delete = None
    print("ok a replacement between HEAD and DELETE survived the stale conditional request")


def competing(q):
    store = q.store
    q.complete()
    q.age(90)
    before = etag(q.files()[q.head])
    gate = threading.Barrier(2, timeout=15)

    def race(key, body):
        if key == q.head and expired(body):
            gate.wait()

    start = len(store.audit)
    store.before_put = race
    try:
        with subprocess.Popen(q.sweep_cmd(), env=q.client, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as first:
            q.sweep()
            out, log = first.communicate(timeout=40)
            if first.returncode or out:
                raise RuntimeError(f"competing collector failed: {log!r}")
    finally:
        store.before_put = None
    ops = store.audit[start:]
    writes = [op for op in ops if op.method == "PUT" and op.key == q.head]
    if sorted(op.status for op in writes) != [200, 412] or any(op.match != before for op in writes):
        raise RuntimeError(f"expected two collectors racing on the original head: {writes}")
    q.gone()
    print("ok two result collectors raced on the original validator and only one tombstone won")


def replay_race(q):
    store = q.store
    q.complete()
    answer = q.retained()
    reading, release = threading.Event(), threading.Event()

    def hold(key):
        if key == answer and not reading.is_set():
            reading.set()
            release.wait(45)

    store.before_get = hold
    try:
        with q.coordinator() as proc:
            try:
                wait_for(proc, reading.is_set, "answer read")
                q.age(90)
                q.sweep()
                pinned = q.files()
                if answer not in pinned or not expired(pinned[q.head]):
                    raise RuntimeError("retirement must fence new readers and keep the active reader's data")
            finally:
                release.set()
            q.finish(proc, fail=True)
    finally:
        store.before_get = None
    q.sweep()
    q.gone()
    print("ok expiry during a paused answer read produced no partial stdout")


def late_worker(q):
    store = q.store
    sent, deliver = threading.Event(), threading.Event()
    delayed = []

    def hold(key, body):
        with store.lock:
            if delayed or not key.startswith(q.root + "/p") or not key.endswith(".parquet"):
                return
            delayed.append(key)
        sent.set()
        deliver.wait(45)

    accepted = threading.Event()
    store.after_put = lambda key, body: accepted.set() if delayed and key == delayed[0] else None
    store.before_put = hold
    try:
        with q.workers(), q.coordinator() as proc:
            try:
                wait_for(proc, sent.is_set, "worker upload")
                proc.kill()
                proc.communicate(timeout=10)
                with q.workers():
                    q.run()
                q.retained()
                deliver.set()
                # The replacement left the original worker's connection outstanding.
                if not accepted.wait(15):
                    raise RuntimeError("the stalled upload never reached the store")
            finally:
                deliver.set()
    finally:
        store.before_put = store.after_put = None
    if delayed[0] not in q.files():
        raise RuntimeError("no stale upload to retry")
    q.sweep()
    q.retained()
    q.replay()
    print("ok delayed worker PUT arriving after successful takeover was collected on the next pass")


def legacy(q):
    current = q.a.binary
    q.a.binary = q.a.previous.resolve(strict=True)
    try:
        q.complete(None)
    finally:
        q.a.binary = current
    q.age(365 * DAY)
    before = q.files()
    if not any(key.endswith(".parquet") for key in before):
        raise RuntimeError("previous release lacks retained exchange files")
    with q.store.lock:
        q.store.put(f"{q.prefix}/completed/{q.uid}", q.uid.encode(), None, "*")
    q.sweep()
    q.run(extra=retention(1000))
    if q.files() != before:
        raise RuntimeError("old query acquired a new expiry policy")
    print("ok a pre-policy completed query survived discovery and replayed on upgrade")


def check(a, directory):
    with storage(False) as (env, store):
        root = "s3://bucket/results-" + secrets.token_hex(8)
        invoke(a.binary, env, """CREATE TABLE t(k BIGINT);
            INSERT INTO t SELECT i%6000 FROM range(0,12000) t(i);
            INSERT INTO t SELECT i%6000 FROM range(12000,24000) t(i)""", a.workers, folder=root + "/input")
        sql = f"SELECT k,count(*) n FROM '{root}/input/t/metadata/v3.metadata.json' GROUP BY k ORDER BY k"

        def query(expression=sql):
            return Result(a, directory, store, env, root + "/" + secrets.token_hex(8), expression)

        automatic(query())
        policy_binding(query(), query())
        interrupted(query())
        denied(query())
        damaged(query())
        unsupported(query())
        unsafe_store(query())
        competing(query())
        replay_race(query())
        late_worker(query())
        large = query(sql.replace("count(*) n", "repeat('ab',800) txt,count(*) n"))
        large.complete()
        answer = large.retained()
        if len(large.expected) <= 8 * 1024 * 1024 or answer + ".claim" not in large.files():
            raise RuntimeError("no multipart claim")
        if not any(op.key == answer and op.method == "POST" and "uploadId=" in op.query and op.status == 200
                   for op in store.audit):
            raise RuntimeError("missing multipart completion")
        large.replay()
        large.age(90)
        large.sweep()
        large.gone()
        print("ok multipart answer and claim remained replayable until expiry")
        if a.previous:
            legacy(query())
        if any(op.method == "DELETE" and op.key.startswith(root + "/input/") for op in store.audit):
            raise RuntimeError("collector touched source data")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers, args.lease_ms, args.temp_only = 4, 1000, True
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        check(args, Path(folder).resolve())
