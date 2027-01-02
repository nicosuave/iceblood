#!/usr/bin/env python3
"""Run hard-cutoff and legacy result races against real coordinators and the S3 double."""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import tempfile
import threading
from urllib.parse import parse_qs

from distributed import invoke, reap_engines
from distributed_coordinator_loss import wait_for
from distributed_results import Result, retention, storage


def policy_fixture(q, version):
    """Install the specified sealed record version without changing its original age."""
    with q.store.lock:
        h = json.loads(q.store.objects[q.head])
        policy = h["result_policy"]
        if version:
            policy["cutoff"] = version
        else:
            policy.pop("cutoff", None)
        h["seal"] = ""
        h["seal"] = hashlib.sha256(json.dumps(h, separators=(",", ":")).encode()).hexdigest()
        q.store.objects[q.head] = json.dumps(h, separators=(",", ":")).encode()


def missing_date(q):
    q.complete()
    answer = q.retained()
    store = q.store
    policy_fixture(q, "sealed-head-v1")
    before = q.files()
    modified = store.modified[q.head]
    store.omit_date = q.head
    try:
        start = len(store.audit)
        with q.coordinator(extra=retention(0)) as proc:
            q.finish(proc, fail=True)
        if any(op.key == answer for op in store.audit[start:]):
            raise RuntimeError("started fetching an answer with no trusted time")
        q.sweep(code=1)
        if before != q.files() or modified != store.modified[q.head]:
            raise RuntimeError("uncertain clock evidence authorized a mutation")
        policy_fixture(q, None)
        q.replay()
    finally:
        store.omit_date = None
    policy_fixture(q, "sealed-head-v1")
    q.run(extra=retention(0))
    if before != q.files() or modified != store.modified[q.head]:
        raise RuntimeError("result attachment changed the publication clock or payload")
    policy_fixture(q, "unknown")
    q.age(90)
    unknown = q.files()
    q.sweep(code=1)
    with q.coordinator() as proc:
        q.finish(proc, fail=True)
    if q.files() != unknown:
        raise RuntimeError("unknown retention format authorized deletion or replay")


def transfer(q, sweep):
    q.complete()
    answer = q.retained()
    policy_fixture(q, "sealed-head-v1")
    store = q.store
    reading, release = threading.Event(), threading.Event()

    def hold(key):
        if key == answer:
            reading.set()
            release.wait(45)

    store.before_get = hold
    try:
        with q.coordinator() as proc:
            try:
                wait_for(proc, reading.is_set, "replay range GET")
                if not any(k.startswith(q.root + "/readers/") for k in q.files()):
                    raise RuntimeError("unregistered durable reader")
                q.age(90)
                if sweep:
                    q.sweep()
                    files = q.files()
                    if answer not in files or not json.loads(files[q.head])["identity"].startswith("expired/result/"):
                        raise RuntimeError("retirement did not fence admission and preserve pinned data")
            finally:
                release.set()
            q.finish(proc, fail=True)
    finally:
        store.before_get = None
    if any(k.startswith(q.root + "/readers/") for k in q.files()):
        raise RuntimeError("failed delivery leaked its reader pin")
    q.sweep()
    q.gone()


def cursor(q):
    # Delete each marker as it is consumed. Offset-based continuation would
    # skip every second page when the inventory changes under the scanner.
    store = q.store
    keys = [f"{q.prefix}/active/{i:032x}" for i in range(11)]
    with store.lock:
        for key in keys:
            store.put(key, key[-32:].encode(), None, "*")
    store.page_size = 2

    def retire(key):
        if key.endswith("/head"):
            marker = f"{q.prefix}/active/{key.split('/')[-2][-32:]}"
            with store.lock:
                store.objects.pop(marker, None)

    store.before_get = retire
    first = len(store.audit)
    try:
        q.sweep()
    finally:
        store.page_size = 1000
        store.before_get = None
    if any(key in store.objects for key in keys):
        raise RuntimeError("a changed index skipped a scheduled cleanup page")
    if not any("start-after" in parse_qs(op.query) for op in store.audit[first:]):
        raise RuntimeError("scheduled sweep did not use its key cursor")


def check(args, directory):
    with storage(False) as (env, store):
        root = "s3://bucket/cutoff-" + secrets.token_hex(8)
        invoke(args.binary, env, """CREATE TABLE t(k BIGINT);
            INSERT INTO t SELECT i%6000 FROM range(0,12000) t(i);
            INSERT INTO t SELECT i%6000 FROM range(12000,24000) t(i)""", args.workers, folder=root + "/input")
        sql = f"SELECT k,count(*) n FROM '{root}/input/t/metadata/v3.metadata.json' GROUP BY k ORDER BY k"

        def query():
            return Result(args, directory, store, env, root + "/" + secrets.token_hex(8), sql)

        missing_date(query())
        transfer(query(), sweep=False)
        transfer(query(), sweep=True)
        cursor(query())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers, args.lease_ms, args.temp_only = 4, 1000, True
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        check(args, Path(folder).resolve())
