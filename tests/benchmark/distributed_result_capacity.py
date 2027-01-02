#!/usr/bin/env python3
"""Exercise durable result admission, blocked stdout and interrupted range reads on real CLI processes."""
import argparse
from pathlib import Path
import secrets
import select
import signal
import tempfile
import threading

from distributed import invoke, reap_engines
from distributed_coordinator_loss import wait_for
from distributed_results import Result, storage


def replay(q, scratch):
    return q.coordinator(implicit=True, extra=["--exchange-dir", scratch, "--exchange-mb", "1"])


def pins(q):
    return {key for key in q.files() if key.startswith(q.root + "/readers/")}


def interrupt_download(q, scratch, answer):
    fetching, release = threading.Event(), threading.Event()

    def pause(key):
        if key == answer:
            fetching.set()
            release.wait(30)

    q.store.before_get = pause
    try:
        with replay(q, scratch) as reader:
            wait_for(reader, fetching.is_set, "paused result GET")
            if len(pins(q)) != 1:
                raise RuntimeError("the paused GET does not hold exactly one reader pin")
            reader.send_signal(signal.SIGINT)
            out, log = reader.communicate(timeout=14)
            if (out or reader.returncode not in (-signal.SIGINT, 130) or pins(q)
                    or b"durable result already published" not in log):
                raise RuntimeError(f"interrupted GET returned output or leaked a pin: {log!r}")
    finally:
        release.set()
        q.store.before_get = None
    with replay(q, scratch) as retry:
        q.finish(retry)


def blocked_output(q, publisher, scratch, answer):
    with replay(q, scratch) as slow:
        if not select.select([slow.stdout], [], [], 15)[0] or slow.stdout.read(1) != q.expected[:1]:
            raise RuntimeError("replay never started writing the committed CSV")
        if pins(q):
            raise RuntimeError("a blocked local pipe retained a remote pin")
        start = len(q.store.audit)
        with replay(q, scratch) as refused:
            log = q.finish(refused, fail=True)
        if ("capacity" not in log or pins(q) or slow.poll() is not None
                or any(op.key == answer for op in q.store.audit[start:])):
            raise RuntimeError(f"another replay fetched data or escaped aggregate admission: {log}")
        # A new query with a larger budget still shares the first reader's
        # directory. It must fail while staging, before any result PUT.
        with publisher.workers(), publisher.coordinator(implicit=True, extra=["--exchange-dir", scratch]) as pending:
            log = publisher.finish(pending, fail=True)
        if "--exchange-mb" not in log or any("/answer-" in key for key in publisher.files()):
            raise RuntimeError(f"concurrent publisher exceeded the active directory limit: {log}")
        slow.send_signal(signal.SIGINT)
        # Do not drain stdout until the writer has actually exited.
        if slow.wait(timeout=14) not in (-signal.SIGINT, 130):
            raise RuntimeError("a stalled replay did not exit on SIGINT")
        slow.communicate(timeout=5)
    with replay(q, scratch) as retry:
        q.finish(retry)
    with replay(q, scratch) as broken:
        broken.stdout.close()
        if broken.wait(timeout=15) == 0 or pins(q):
            raise RuntimeError("a broken pipe reported success or leaked a reader pin")
    with replay(q, scratch) as retry:
        q.finish(retry)


def check(args, directory):
    with storage(False) as (env, store):
        root = "s3://bucket/capacity-" + secrets.token_hex(8)
        invoke(args.binary, env, """CREATE TABLE t(k BIGINT);
            INSERT INTO t SELECT i%6000 FROM range(0,12000) t(i);
            INSERT INTO t SELECT i%6000 FROM range(12000,24000) t(i)""", args.workers, folder=root + "/input")
        sql = f"SELECT k,repeat('ab',60) txt,count(*) n FROM '{root}/input/t/metadata/v3.metadata.json' GROUP BY k ORDER BY k"
        q = Result(args, directory, store, env, root + "/results", sql)
        if not 524288 < len(q.expected) < 1048576:
            raise RuntimeError("one CSV must fit and two must exceed the 1 MiB admission limit")
        q.complete(300000)
        answer = q.retained()
        scratch = directory / "scratch"
        scratch.mkdir(mode=0o700)
        interrupt_download(q, scratch, answer)
        publisher = Result(args, directory, store, env, root + "/publisher", sql)
        blocked_output(q, publisher, scratch, answer)
        q.retained()
        q.check_calls(producer=2, owner=2)
        print("ok interrupted GET, concurrent replay, stalled and broken pipes, exact offline retry")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers, args.lease_ms, args.temp_only = 4, 1000, True
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        check(args, Path(folder).resolve())
