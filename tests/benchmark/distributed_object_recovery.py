#!/usr/bin/env python3
"""Exercise election, fencing and recovery without shared coordinator or worker storage.

    python3 tests/benchmark/distributed_object_recovery.py ./iceblood
    python3 tests/benchmark/distributed_object_recovery.py ./iceblood --moto

The default is a loopback S3 protocol double with conditional writes and fault
injection. --moto uses moto[server] for the storage calls and exercises the
process failures without injecting HTTP faults inside the object store.
"""
import argparse
from collections import Counter
from contextlib import closing, contextmanager, ExitStack
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import time

from distributed import invoke, reap_engines, server
from distributed_adaptive import cases
from distributed_coordinator_loss import wait_for
from distributed_object_store import etag, object_store
from distributed_stream import gateway, MARKER


@contextmanager
def storage(moto):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "ICEBERG_", "ICEBLOOD_", "OTEL_"))}
    if not moto:
        with object_store() as store:
            yield store.env(env), store
        return
    import boto3
    import logging
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    from moto.server import ThreadedMotoServer
    service = ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
    service.start()
    try:
        endpoint = f"http://127.0.0.1:{service.get_host_and_port()[1]}"
        s3 = boto3.client("s3", endpoint_url=endpoint, aws_access_key_id="test", aws_secret_access_key="test",
                          region_name="us-east-1")
        s3.create_bucket(Bucket="bucket")
        yield dict(env, AWS_ENDPOINT_URL=endpoint, AWS_REGION="us-east-1",
                   AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test"), None
    finally:
        service.stop()


def names(body):
    return {r["name"] for r in json.loads(body).get("records", [])}


def counts(calls):
    return Counter(role for role, _ in calls)


class Query:
    def __init__(self, a, folder, store, env, prefix, sql):
        self.a, self.folder, self.store = a, folder, store
        self.prefix = prefix
        self.token = secrets.token_hex(24)
        self.client = dict(env, ICEBLOOD_WORKER_TOKEN=self.token)
        self.host = dict(env, ICEBLOOD_TOKEN=self.token)
        self.calls = []
        self.held = threading.Event()
        self.release = threading.Event()
        self.lock = threading.Lock()
        self.pause = None
        self.prepare(sql)
        if len(self.expected.splitlines()) != 6001:
            raise RuntimeError("expected 6000 groups")

    def prepare(self, sql):
        self.calls.clear()
        self.uid = secrets.token_hex(16)
        self.root = f"{self.prefix}/iceblood-exchange-{self.uid}"
        self.head = self.root + "/head"
        self.sql = sql
        self.expected = invoke(self.a.binary, self.client, sql, self.a.workers)[0].stdout.encode()

    def observe(self, worker, path, body, headers):
        if path == "/v1/query":
            kind = "producer" if body.startswith(MARKER) else "owner"
            with self.lock:
                self.calls.append((kind, headers["Iceblood-Query-Id"]))
                stop = self.pause == (kind, counts(self.calls)[kind])
            if stop:
                self.held.set()
                self.release.wait(60)
        return False

    @contextmanager
    def workers(self, prefix=None, *, count=2):
        # Use private local scratch everywhere. A fresh cohort never sees a file
        # from a previous cohort, even when both cohorts run on the same host.
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp, ExitStack() as stack:
            self.urls = []
            for i in range(count):
                root = Path(tmp) / str(i)
                root.mkdir(mode=0o700)
                option = "--temp" if self.a.temp_only else "--exchange-root"
                addr, _ = stack.enter_context(server(self.a, self.host,
                    extra=[option, root, "--recovery-store", prefix or self.prefix]))
                self.urls.append(stack.enter_context(gateway(addr.removeprefix("http://"), i, root, cut=self.observe)))
            try:
                yield
            finally:
                self.release.set()

    @contextmanager
    def coordinator(self, sql=None, *, implicit=False, lease=None, workers=4, extra=()):
        with tempfile.TemporaryDirectory(dir=self.folder) as scratch:
            workspace = [] if implicit else ["--exchange-dir", scratch, "--worker-writes"]
            cmd = [self.a.binary, "--no-init", "--workers", str(workers), "--memory", "512", "--stats",
                   "--distributed", ",".join(self.urls), *workspace, "--typed-fragments", "--native-fragments", "--adaptive-stages",
                   "--reuse-partitions", "--durable-id", self.uid, "--recovery-store", self.prefix,
                   "--lease-ms", str(lease or self.a.lease_ms), *extra, sql or self.sql]
            proc = subprocess.Popen(cmd, env=dict(self.client, TMPDIR=scratch), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                yield proc
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate(timeout=10)

    def finish(self, proc, *, fail=False):
        out, log = proc.communicate(timeout=60)
        valid = proc.returncode > 0 and not out if fail else proc.returncode == 0 and out == self.expected
        if not valid:
            raise RuntimeError(f"unexpected coordinator outcome pid={proc.pid} rc={proc.returncode}, "
                               f"expect_failure={fail}, {len(out)} stdout bytes\n{log.decode()}")
        return log.decode()

    def check_head(self, *, repair=None):
        if self.store is None:
            return
        with self.store.lock:
            journal = [op for op in self.store.audit
                       if op.key.startswith(self.root + "/") and "/probe-" not in op.key]
            if not journal or "result" not in names(self.store.objects[self.head]):
                raise RuntimeError("no terminal head")
            claims = set()
            for op in journal:
                if op.status != 200:
                    continue
                # Multipart checkpoint uploads reserve the key with an
                # exclusive PUT before uploading or completing any parts.
                part = op.method == "PUT" and "partNumber=" in op.query
                if (part or op.method == "POST") and "uploadId=" in op.query:
                    if op.key not in claims:
                        raise RuntimeError(f"unclaimed multipart checkpoint: {op.key}")
                elif op.method == "PUT":
                    if op.create != "*" and not (op.match and op.key == self.head) and (op.key, op.match) != repair:
                        raise RuntimeError(f"unconditional publication: {op.key}")
                    if op.key.endswith(".claim"):
                        claims.add(op.key.removesuffix(".claim"))
            heads = [json.loads(body) for key, body in self.store.heads if key == self.head]
            seen = {}
            for head in heads:
                records = {entry["name"]: entry["digest"] for entry in head.get("records", [])}
                # The result CAS may discard obsolete task records. Before it,
                # every previously accepted binding is immutable.
                if "result" in seen or any(records[name] != seen[name] for name in records.keys() & seen.keys()):
                    raise RuntimeError("rewrote a committed record")
                if "result" in records and "result_policy" in head:
                    if records.keys() != (seen.keys() & {"write-base", "write-decision"}) | {"result"}:
                        raise RuntimeError("wrong set of committed replay dependencies")
                elif not seen.keys() <= records.keys():
                    raise RuntimeError("lost committed records before result publication")
                seen = records
            if len({h["revision"] for h in heads}) != len(heads):
                raise RuntimeError("repeated a revision")

    def check_calls(self, **expected):
        if counts(self.calls) != Counter(expected) or len(set(self.calls)) != len(self.calls):
            raise RuntimeError(f"unexpected task dispatches {self.calls}, expected {expected}")
        self.check_head()

    def replay(self):
        # No worker process is running. A fresh CLI must fetch the entire answer.
        with self.coordinator() as proc:
            self.finish(proc)
        with self.coordinator(self.sql + " LIMIT 2") as proc:
            self.finish(proc, fail=True)


def kill_and_recover(q, *, damage=False):
    # Both base scans, both group writers, and one final owner have completed.
    # Destroy every process and all local files before the next coordinator.
    q.pause = "owner", 2
    with q.workers(), q.coordinator() as leader:
        wait_for(leader, q.held.is_set, "second owner response")
        if q.store:
            def one_owner():
                with q.store.lock:
                    return any(key.startswith("owner-") for key in names(q.store.objects[q.head]))
            wait_for(leader, one_owner, "first owner checkpoint")
        else:
            time.sleep(0.5)
        leader.kill()
        out, _ = leader.communicate(timeout=10)
        if out or leader.returncode != -signal.SIGKILL:
            raise RuntimeError("leader produced partial output")
    if q.store:
        # No checkpoint data or result may be inferred from a prefix listing.
        with q.store.lock:
            q.store.objects[q.root + "/uncommitted.winner"] = b"uncommitted attempt"
        if damage:
            damage_run(q)
            return
    with q.workers(count=3), q.coordinator() as replacement:
        log = q.finish(replacement)
        if "durable producers: 4 restored of 4" not in log or "durable owners: 1 restored of 2" not in log:
            raise RuntimeError(f"lost completed tasks\n{log}")
        q.check_calls(producer=4, owner=3)
        if q.store:
            with q.store.lock:
                identities = {json.loads(body)["identity"] for key, body in q.store.heads if key == q.head}
            if len(identities) != 1:
                raise RuntimeError("takeover rewrote the request identity")
    # All workers have exited. Replaying a sealed result needs no knowledge
    # of the old width, but must still reject changed SQL under the same ID.
    q.urls.append("https://unused.invalid")
    q.replay()
    print("ok replaced 2 workers with 3, restored 4 producers and 1 owner, repeated 1 owner")


def damage_run(q):
    store = q.store
    head = json.loads(store.objects[q.head])

    def runs(kind, suffix):
        record = next(r for r in head["records"] if r["name"].startswith(kind + "-"))
        winner = json.loads(store.objects[q.root + "/records/" + record["digest"]])
        prefix = f"{q.root}/p{winner['index']}-{winner['attempt']}/"
        return sorted(k for k in store.objects if k.startswith(prefix) and k.endswith(suffix))

    # Owners remain immutable. A damaged Arrow frame must still fail closed.
    owner = runs("owner", ".arrow")[0]
    original = store.objects[owner]
    store.objects[owner] = bytes([original[0] ^ 1]) + original[1:]
    before = len(q.calls)
    with q.workers(), q.coordinator() as proc:
        q.finish(proc, fail=True)
    if "result" in names(store.objects[q.head]) or counts(q.calls[before:])["producer"]:
        raise RuntimeError("published despite corrupt owner or re-executed healthy producers")
    store.objects[owner] = original

    # The two files belong to the same producer. Neither can be installed
    # until the entire new attempt has been verified against the old winner.
    keys = runs("producer", ".parquet")
    if len(keys) < 2:
        raise RuntimeError("repair test requires two producer partitions")
    first, last = keys[0], keys[-1]
    elected = {key: store.objects[key] for key in keys}
    del store.objects[first]
    bad = bytes([elected[last][0] ^ 1]) + elected[last][1:]
    store.objects[last] = bad
    before = len(q.calls)
    spoiled = []

    def corrupt_attempt(key, body):
        if key.startswith(q.root + "/p") and key.endswith(".parquet") and key not in keys:
            with store.lock:
                store.objects[key] = bytes([body[0] ^ 1]) + body[1:]
                spoiled.append(key)

    store.after_put = corrupt_attempt
    try:
        with q.workers(), q.coordinator() as proc:
            q.finish(proc, fail=True)
        if (not spoiled or counts(q.calls[before:]) != Counter(producer=1) or first in store.objects
                or store.objects.get(last) != bad or "result" in names(store.objects[q.head])):
            raise RuntimeError("trusted a recomputed inventory without validating its bytes")
    finally:
        store.after_put = None

    # Recover a lost conditional PUT reply without electing a second winner.
    store.drop = lambda key, body: key == last
    start = len(store.audit)
    before = len(q.calls)
    owners = sum(name.startswith("owner-") for name in names(store.objects[q.head]))
    # Foreground cleanup may reclaim producer runs immediately after publication.
    repaired = {}
    def observe_result(key, body):
        if key == q.head and "result" in names(body):
            with store.lock:
                repaired.update({k: store.objects.get(k) for k in keys})
    store.before_put = observe_result
    try:
        with q.workers(), q.coordinator() as proc:
            q.finish(proc)
    finally:
        store.before_put = None
    writes = [(op.key, op.create, op.match) for op in store.audit[start:]
              if op.key in keys and op.method == "PUT" and op.status == 200]
    if (counts(q.calls[before:]) != Counter(producer=1, owner=2 - owners)
            or len(set(q.calls)) != len(q.calls) or last not in store.dropped
            or writes != [(first, "*", None), (last, None, etag(bad))]
            or repaired != elected):
        raise RuntimeError(f"incorrect producer repair {writes}, calls {q.calls[before:]}")
    q.check_head(repair=(last, etag(bad)))
    q.replay()
    print("ok corrupt owner refused, recomputation checked, missing and corrupt runs conditionally repaired")


def heartbeat(q):
    # One leader heartbeat interval is longer than the contender's whole
    # requested lease. The contender must respect the incumbent's policy.
    q.pause = "owner", 2
    with q.workers(), q.coordinator(lease=4500, workers=1) as leader:
        wait_for(leader, q.held.is_set, "held worker response")
        with q.store.lock:
            revision = json.loads(q.store.objects[q.head])["revision"]
        with q.coordinator(lease=1000) as standby:
            try:
                time.sleep(6)
                with q.store.lock:
                    heads = [json.loads(v) for k, v in q.store.heads if k == q.head]
                if (standby.poll() is not None or leader.poll() is not None or
                        heads[-1]["lease_ms"] != 4500 or heads[-1]["revision"] < revision + 2 or
                        len({h["generation"] for h in heads}) != 1 or
                        counts(q.calls) != Counter(producer=2, owner=2)):
                    raise RuntimeError("stole a live lease")
            finally:
                q.release.set()
            q.finish(leader)
            q.finish(standby)
        q.check_calls(producer=2, owner=2)
    print("ok single-thread heartbeat prevented takeover during a delayed worker reply")


def simultaneous(q):
    # Force both candidates to observe an absent head before any conditional create.
    race = threading.Barrier(2, timeout=12)
    if q.store:
        def contenders(key, body):
            if key == q.head and key not in q.store.objects:
                race.wait()
        q.store.before_put = contenders
    try:
        with q.workers(count=3 if q.store else 2), q.coordinator(implicit=True) as first:
            # Both candidates saw absence. The loser must authenticate the
            # winning request before adopting its logical partition count.
            q.urls = q.urls[:2]
            with q.coordinator(implicit=True) as second:
                q.finish(first)
                q.finish(second)
            width = int(json.loads(q.store.objects[q.head])["identity"].split("/")[-1]) if q.store else 2
            q.check_calls(producer=2, owner=width)
        if q.store and not any(k == q.head and code == 412 and create == "*"
                               for _, k, code, _, create in q.store.calls):
            raise RuntimeError("first-writer conflict was not exercised")
    finally:
        if q.store:
            q.store.before_put = None
    print("ok default scratch, two simultaneous candidates, one execution, two identical answers")


def stale(q):
    # Freeze a leader with a conditional publication already on the wire.
    # A resumed stale request must be rejected by S3 itself.
    sent, deliver = threading.Event(), threading.Event()
    store = q.store
    if store:
        def delay(key, body):
            if key == q.head and not sent.is_set() and any(n.startswith("owner-") for n in names(body)):
                sent.set()
                deliver.wait(60)
        store.before_put = delay
    else:
        q.pause = "owner", 2
    with q.workers(), q.coordinator() as leader:
        try:
            wait_for(leader, (sent if store else q.held).is_set, "paused leader")
            os.kill(leader.pid, signal.SIGSTOP)
            with q.coordinator() as follower:
                q.finish(follower)
            if store:
                with store.lock:
                    initial = store.objects[q.head]
                    at = len(store.calls)
            deliver.set()
            q.release.set()
            os.kill(leader.pid, signal.SIGCONT)
            q.finish(leader, fail=True)
            if store:
                with store.lock:
                    if initial != store.objects[q.head] or not any(
                            k == q.head and code == 412 and match for _, k, code, match, _ in store.calls[at:]):
                        raise RuntimeError("stale publication was not fenced")
            q.check_head()
        finally:
            deliver.set()
            if store:
                store.before_put = None
    print("ok stalled leader fenced after standby takeover, no stale output")


def dropped(q):
    q.store.drop = lambda key, body: key == q.head and "result" in names(body)
    with q.workers(), q.coordinator() as proc:
        q.finish(proc)
        q.check_calls(producer=2, owner=2)
    if q.head not in q.store.dropped:
        raise RuntimeError("result acknowledgement was not dropped")
    q.replay()
    print("ok lost terminal CAS acknowledgement, one durable result, offline replay")


def damaged(q):
    # Change a committed immutable record independently of its data and ETag.
    with q.workers(), q.coordinator() as proc:
        q.finish(proc)
    store = q.store
    head = json.loads(store.objects[q.head])
    result = next(r for r in head["records"] if r["name"] == "result")
    descriptor = q.root + "/records/" + result["digest"]
    answer, = (key for key in store.objects if key.startswith(q.root + "/answer-"))
    for key in descriptor, answer:
        original = store.objects[key]
        try:
            for bad in None, bytes([original[0] ^ 1]) + original[1:]:
                with store.lock:
                    if bad is None:
                        del store.objects[key]
                    else:
                        store.objects[key] = bad
                with q.coordinator() as proc:
                    q.finish(proc, fail=True)
        finally:
            with store.lock:
                store.objects[key] = original
    q.replay()
    print("ok missing or damaged record and same-length answer refused before stdout")


def wrong_prefix(q):
    wrong = q.prefix + "-other"
    with q.workers(prefix=wrong), q.coordinator() as proc:
        log = q.finish(proc, fail=True)
    if "prefix mismatch" not in log:
        raise RuntimeError(f"did not reject mismatched worker prefix: {log}")
    with q.store.lock:
        bad = [key for key in q.store.objects if key.startswith(wrong + "/") or
               (key.startswith(q.root + "/") and key.endswith((".parquet", "/inventory", ".arrow", ".csv")))]
    if bad:
        raise RuntimeError(f"wrote through a mismatched recovery prefix: {bad}")
    print("ok wrong worker prefix refused before writing data")


def conflicts(q, fail):
    # A 409 without a winner is transient. Give up if no object ever appears.
    q.store.head_conflicts = 6 if fail else 1
    try:
        with q.workers(), q.coordinator() as proc:
            q.finish(proc, fail=fail)
        if fail:
            if q.store.head_conflicts != 1 or q.head in q.store.objects or q.calls:
                raise RuntimeError("expected exactly five conflicts with no dispatch or publication")
            print("ok stopped after five consecutive 409s without a winner")
        else:
            q.check_calls(producer=2, owner=2)
            print("ok retried transient 409")
    finally:
        q.store.head_conflicts = 0


def unsafe_store(q, mode):
    setattr(q.store, mode, True)
    try:
        with q.workers(), q.coordinator() as proc:
            q.finish(proc, fail=True)
        if q.calls:
            raise RuntimeError(f"dispatched on unsafe store {mode}: {q.calls}")
    finally:
        setattr(q.store, mode, False)
    print("ok refused", mode, "before dispatch")


def multipart(q):
    import boto3
    with q.workers(), q.coordinator() as proc:
        q.finish(proc)
        q.check_calls(producer=2, owner=2)
    q.replay()
    with closing(boto3.client("s3", endpoint_url=q.client["AWS_ENDPOINT_URL"], aws_access_key_id="test",
                      aws_secret_access_key="test", region_name="us-east-1")) as s3:
        prefix = q.root.removeprefix("s3://bucket/") + "/"
        head = json.loads(s3.get_object(Bucket="bucket", Key=prefix + "head")["Body"].read())
        answer = prefix + "answer-" + head["generation"] + ".csv"
        info = s3.head_object(Bucket="bucket", Key=answer)
        if info["ContentLength"] != len(q.expected) or not info["ETag"].endswith('-2"'):
            raise RuntimeError(f"expected two-part answer, got {info}")
    print("ok uploaded and replayed", len(q.expected), "bytes in two parts")


def matrix(q, table):
    queries = list(cases(table)) + [
        ("gather", f"SELECT sum(k),min(v),max(k) FROM {table} WHERE k<4200", [], []),
        ("raw", f"SELECT count(distinct k),count(distinct v),sum(v) FROM {table}", [], []),
        ("empty", f"SELECT k,count(*) FROM {table} WHERE k<0 GROUP BY k", [], []),
        ("one owner", f"SELECT k,count(*) FROM {table} WHERE k=1 GROUP BY k", [], []),
    ]
    replay = []
    with q.workers():
        for name, sql, signals, reads in queries:
            q.prepare(sql)
            with q.coordinator(implicit=True) as proc:
                log = q.finish(proc)
            q.check_head()
            actual = re.findall(r"^remote read: stage \d+, (\w+),", log, re.M)
            if (sorted(actual) != sorted(reads) or bool(signals) != ("distributed graph:" in log)
                    or any(not re.search(pattern, log) for pattern in signals)):
                raise RuntimeError(f"{name} wrong object-backed layout\n{log}")
            replay.append((name, q.uid, sql, q.expected))
    for name, q.uid, q.sql, q.expected in replay:
        q.replay()
        print("ok", name, "offline replay", len(q.expected.splitlines()) - 1, "rows")


def check(a, folder):
    with storage(a.moto) as (env, store):
        root = f"s3://bucket/suite-{secrets.token_hex(8)}"
        invoke(a.binary, env, """CREATE TABLE t(k BIGINT,v BIGINT);
            INSERT INTO t SELECT i%6000,CASE WHEN i%7<>0 AND i%20<>0 THEN i%7 END FROM range(0,12000) t(i);
            INSERT INTO t SELECT i%6000,CASE WHEN i%7<>0 AND i%20<>0 THEN i%7 END FROM range(12000,24000) t(i)""", a.workers, folder=root + "/input")
        table = f"'{root}/input/t/metadata/v3.metadata.json'"
        simple = f"SELECT k,count(*) n FROM {table} GROUP BY k ORDER BY k"
        graph = next(cases(table))[1]

        def query(sql=simple):
            return Query(a, folder, store, env, root + "/exchange", sql)

        if a.matrix:
            return matrix(query(), table)
        simultaneous(query())
        kill_and_recover(query(graph))
        stale(query())
        if a.moto:
            multipart(query(f"SELECT k,repeat('ab',800) txt,count(*) FROM {table} GROUP BY k ORDER BY k"))
        if store:
            dropped(query())
            damaged(query())
            kill_and_recover(query(), damage=True)
            unsafe_store(query(), "bad_etag")
            unsafe_store(query(), "ignore_match")
            unsafe_store(query(), "ignore_create")
            conflicts(query(), fail=False)
            conflicts(query(), fail=True)
            wrong_prefix(query())
            heartbeat(query())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--matrix", action="store_true", help="run the layout and offline replay matrix instead of fault tests")
    parser.add_argument("--moto", action="store_true", help="use a local Moto S3 server")
    parser.add_argument("--temp-only", action="store_true", help="start workers without --exchange-root")
    parser.add_argument("--lease-ms", type=int, default=3000)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    # boto3 imports concurrent.futures. Keep the local concurrent.py out of the way.
    if args.moto and Path(sys.path[0]).resolve() == Path(__file__).resolve().parent:
        sys.path.pop(0)
    with reap_engines(), tempfile.TemporaryDirectory() as d:
        check(args, Path(d).resolve())
