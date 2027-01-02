#!/usr/bin/env python3
"""Exercise durable S3 delivery with concurrent CLI readers and blocked stdout.

    python3 tests/benchmark/distributed_delivery_pressure.py ./iceblood

Workers exit after publication. Each attachment gets fresh scratch and its
own pipe. Only S3 modification times are adjusted to cross retention limits.
"""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import select
import signal
import tempfile
import threading
import time

from distributed import invoke, reap_engines
from distributed_coordinator_loss import wait_for
from distributed_object_store import etag
from distributed_results import Result, storage


def pins(q):
    return {k for k in q.files() if k.startswith(q.root + "/readers/")}


def new_pin(q, previous):
    current = pins(q)
    if not previous < current or len(current) != len(previous) + 1:
        raise RuntimeError(f"expected one independent reader pin: {previous} -> {current}")
    return (current - previous).pop()


def prefix(q, proc, size):
    # Read exactly to an unaligned offset without buffering bytes needed by
    # communicate(). Leave the remainder large enough to fill the pipe.
    deadline = time.monotonic() + 30
    at = 0
    while at < size:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([proc.stdout], [], [], remaining)[0]:
            raise RuntimeError(f"stdout stalled after {at} bytes, wanted {size}")
        part = os.read(proc.stdout.fileno(), min(8191, size - at))
        if not part or part != q.expected[at:at + len(part)]:
            raise RuntimeError(f"unexpected stdout at offset {at}, pid={proc.pid}")
        at += len(part)
    if proc.poll() is not None or size >= len(q.expected):
        raise RuntimeError("did not stop partway through delivery")


def interrupted(q):
    q.complete(ms=300000)
    answer = q.retained()
    original = q.files()
    published = q.store.modified[q.head]
    with ExitStack() as readers:
        def block(size):
            proc = readers.enter_context(q.coordinator())
            prefix(q, proc, size)
            if pins(q):
                raise RuntimeError("a fully staged reader retained a remote pin")
            return proc

        # Both readers must still be delivering when the third loses stdout.
        lost = block(31)
        offset = 64 * 1024 + 3
        cancelled = block(offset)
        broken = block(1024 * 1024 + 37)
        broken.stdout.close()
        _, log = broken.communicate(timeout=16)
        if broken.returncode not in (1, -signal.SIGPIPE, 128 + signal.SIGPIPE):
            raise RuntimeError(f"broken pipe exit {broken.returncode}: {log!r}")
        if pins(q):
            raise RuntimeError("handled stdout failure leaked a pin")

        # Do not drain the pipe to help the cancellation complete.
        cancelled.send_signal(signal.SIGINT)
        cancelled.wait(timeout=16)
        rest, log = cancelled.communicate(timeout=5)
        end = offset + len(rest)
        if (cancelled.returncode not in (-signal.SIGINT, 128 + signal.SIGINT)
                or end >= len(q.expected) or rest != q.expected[offset:end]):
            raise RuntimeError(f"cancelled delivery exit {cancelled.returncode}, {end} bytes: {log!r}")
        lost.kill()
        rest, log = lost.communicate(timeout=10)
        if lost.returncode != -signal.SIGKILL or rest != q.expected[31:31 + len(rest)]:
            raise RuntimeError(f"unexpected reader death: {lost.returncode} {log!r}")

    if pins(q):
        raise RuntimeError("an interrupted output retained a remote pin")
    # SIGKILL during GET, before the local checksum, must leave the remote
    # pin behind. A separate reader cannot retire it on successful replay.
    fetching, release = threading.Event(), threading.Event()

    def hold(key):
        if key == answer:
            fetching.set()
            release.wait(60)

    q.store.before_get = hold
    try:
        with q.coordinator() as fetching_reader:
            wait_for(fetching_reader, fetching.is_set, "paused GET before reader death")
            abandoned = {new_pin(q, set())}
            fetching_reader.kill()
            out, _ = fetching_reader.communicate(timeout=10)
            if out or fetching_reader.returncode != -signal.SIGKILL or pins(q) != abandoned:
                raise RuntimeError("a failed GET exposed bytes or lost its pin")
    finally:
        q.store.before_get = None
        release.set()
    q.run()
    if (q.retained(abandoned) != answer or not original.items() <= q.files().items()
            or q.store.modified[q.head] != published):
        raise RuntimeError("replay changed the publication or an earlier reader's pin")
    print("ok broken pipe, blocked SIGINT and SIGKILL, offline replay from byte zero")

    q.age(360)
    q.sweep()
    files = q.files()
    if (not json.loads(files[q.head])["identity"].startswith("expired/result/")
            or pins(q) != abandoned or files.get(answer) != q.expected):
        raise RuntimeError("retirement reclaimed a pin before its hour elapsed")
    with q.store.lock:
        for key in abandoned:
            q.store.modified[key] -= 3610
    q.sweep()
    q.gone()
    for key in abandoned:
        if not any(op.key == key and op.method == "DELETE" and op.status == 204
                   and op.match == etag(key.rsplit("/", 1)[1].encode()) for op in q.store.audit):
            raise RuntimeError(f"missing conditional reclamation of {key}")
    print("ok abandoned pins protected the retired answer until their own expiry")


def competing(q):
    q.complete(ms=300000)
    answer = q.retained()
    fetching, release = threading.Event(), threading.Event()

    def hold(key):
        if key == answer:
            fetching.set()
            release.wait(60)

    with q.coordinator() as slow:
        size = 1024 * 1024 + 7
        prefix(q, slow, size)
        if pins(q):
            raise RuntimeError("local delivery retained the remote result")
        q.store.before_get = hold
        try:
            with q.coordinator() as late:
                try:
                    wait_for(late, fetching.is_set, "competing reader's answer GET")
                    waiting = new_pin(q, set())
                    q.age(360)
                    q.sweep()
                    files = q.files()
                    if (not json.loads(files[q.head])["identity"].startswith("expired/result/")
                            or pins(q) != {waiting} or files.get(answer) != q.expected):
                        raise RuntimeError("expiry failed to fence admission while preserving the active GET")
                finally:
                    release.set()
                log = q.finish(late, fail=True)
                if "expired" not in log.lower():
                    raise RuntimeError(f"competing reader failed for another reason: {log}")
        finally:
            q.store.before_get = None

        if pins(q):
            raise RuntimeError("the rejected reader failed to release only its own pin")
        q.refuse()
        q.sweep()
        q.gone()
        if slow.poll() is not None or pins(q) or answer in q.files():
            raise RuntimeError("cleanup disrupted a backpressured reader")
        tail, log = slow.communicate(timeout=45)
        if slow.returncode or tail != q.expected[size:]:
            raise RuntimeError(f"incorrect delivery after expiry: {slow.returncode}, {len(tail)} bytes: {log!r}")
    if pins(q):
        raise RuntimeError("completed delivery left a reader pin")
    q.sweep()
    q.gone()
    print("ok expiry rejected the stalled GET before stdout, admitted reader delivered every byte once")


def check(args, directory):
    with storage(False) as (env, store):
        root = "s3://bucket/delivery-" + secrets.token_hex(8)
        invoke(args.binary, env, """create table t(k bigint);
            insert into t select i%6000 from range(12000) r(i);
            insert into t select i%6000 from range(12000,24000) r(i)""", args.workers, folder=root + "/input")
        sql = (f"select k,repeat('ab',320) txt,count(*) n from '{root}/input/t/metadata/v3.metadata.json' "
               "group by k order by k")
        for run in (interrupted, competing):
            run(Result(args, directory, store, env, root + "/" + run.__name__, sql))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers, args.lease_ms, args.temp_only = 4, 1000, True
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp).resolve())
