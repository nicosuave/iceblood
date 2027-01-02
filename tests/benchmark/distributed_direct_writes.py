#!/usr/bin/env python3
"""Prove worker-only S3 uploads using a signed request log and injected faults.

    python3 tests/benchmark/distributed_direct_writes.py ./iceblood [--pyiceberg]
    python3 tests/benchmark/distributed_direct_writes.py ./iceblood --compare ./previous

Uses the same Linux worker termination helper as distributed_worker_loss.py.
The comparison runs a clean CTAS per binary and reports S3 Parquet body bytes.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sys
import tempfile

from distributed import invoke, reap_engines
from distributed_object_store import object_store
from distributed_worker_loss import stop_worker
from distributed_write_recovery import Transactions, WAREHOUSE


class DirectWrites(Transactions):
    kill = False

    def observe(self, worker, path, body, headers):
        before = len(self.tasks)
        super().observe(worker, path, body, headers)
        if self.kill and worker == 0 and len(self.tasks) != before and self.tasks[-1][0]:
            # The server has sent a complete response to the proxy, but the CLI
            # has not yet seen its last byte. Drop it and kill the writer.
            self.kill = False
            with self.store.lock:
                self.orphans = [op.key for op in self.store.audit if op.actor == "worker0"
                                and op.method == "PUT" and op.key.startswith(self.data) and op.status == 200]
            self.death = stop_worker(self.pids[worker])
            return True
        return False

    def no_commit(self):
        with self.store.lock:
            if self.key in self.store.objects:
                raise RuntimeError(f"premature metadata commit {self.key}")

    def grant(self, name, root):
        with self.cluster(write_root=root):
            self.setup(name, create=True)
            self.run(fail=True)
            self.no_commit()
            with self.store.lock:
                if any(op.key.startswith(self.data) for op in self.store.audit):
                    raise RuntimeError("unauthorized access to the target table data")
        print("ok", name, "rejected before touching data")

    def verify(self, rejected=()):
        self.check()
        selected = self.selected()
        if len(selected) != 2 or selected.intersection(rejected):
            raise RuntimeError(f"snapshot includes an abandoned attempt {selected} {rejected}")

    def denied(self):
        self.setup("denied", create=True)
        self.store.deny = lambda actor, method, key: key.startswith(self.data) and method == "PUT"
        try:
            self.run(fail=True)
            self.no_commit()
            if not any(op.key.startswith(self.data) and op.status == 403 for op in self.store.audit):
                raise RuntimeError("writer permission failure never exercised")
        finally:
            self.store.deny = None
        self.run()
        self.verify()
        print("ok denied data PUT left no snapshot, same ID recovered after restoring access")

    def lose_reply(self):
        self.setup("ack", create=True)
        self.store.drop = lambda key, body: key.startswith(self.data)
        self.run(fail=True)
        self.no_commit()
        missing = [key for key in self.store.dropped if key.startswith(self.data)]
        if len(missing) != 1:
            raise RuntimeError("did not lose exactly one data PUT acknowledgement")
        if missing[0] not in self.store.objects:
            raise RuntimeError("cleaned before the decision was durable")
        self.run()
        self.verify(missing)
        if missing[0] in self.store.objects:
            raise RuntimeError("unacknowledged data PUT leaked after recovery")
        print("ok lost data PUT acknowledgement, orphan removed and retry committed")

    def lose_worker(self):
        self.setup("killed", create=True)
        self.kill = True
        self.run()
        if self.kill or len(self.orphans) != 1 or len(self.tasks) != 3:
            raise RuntimeError(f"worker did not die after an upload with one retry {self.tasks}")
        self.verify(self.orphans)
        if self.orphans[0] in self.store.objects:
            raise RuntimeError("orphan of the killed worker was not removed")
        print("ok killed worker and engines", self.death, "after final PUT, one retry, abandoned file removed")

    def corrupt_inventory(self):
        self.setup("inventory", create=True)
        root = f"{self.prefix}/iceblood-exchange-{self.id}/"
        altered = []

        def corrupt(key, body):
            if key.startswith(root) and key.endswith("/inventory"):
                footer = json.loads(body)["files"][0]["footer"].encode()
                changed = (b"A" if footer[0] != 65 else b"B") + footer[1:]
                with self.store.lock:
                    altered.append(key)
                    self.store.objects[key] = body.replace(footer, changed, 1)

        self.store.after_put = corrupt
        try:
            self.run(fail="incorrect table inventory digest")
            self.no_commit()
            with self.store.lock:
                state = json.loads(self.store.objects[root + "head"])
            if not altered or any(r["name"].endswith(".winner") for r in state["records"]):
                raise RuntimeError("corrupted receipt became a task winner")
        finally:
            self.store.after_put = None
        self.run()
        self.verify()
        print("ok changed footer rejected before task publication, clean retry succeeded")

    def collision(self, rows, multipart=False):
        # Simulate a competing create just before the single PUT or multipart completion.
        other = {}

        def claim(key, body):
            if key.startswith(self.data):
                with self.store.lock:
                    other[key] = self.store.objects[key] = b"other writer"

        self.store.before_put = claim
        try:
            self.run(fail=True, rows=rows)
            self.no_commit()
        finally:
            self.store.before_put = None
        with self.store.lock:
            conflicts = [op for op in self.store.audit if op.key in other and op.status == 412]
            if not conflicts or any(self.store.objects.get(k) != v for k, v in other.items()):
                raise RuntimeError("writer overwrote or removed a competing object")
            if multipart and not any(op.method == "DELETE" and op.query for op in self.store.audit if op.key in other):
                raise RuntimeError("failed completion did not abort its multipart upload")
        self.run(rows=rows)
        if any(self.store.objects.get(k) != v for k, v in other.items()):
            raise RuntimeError("cleanup removed the competing object after retry")
        return other

    def totals(self, folder):
        result = invoke(self.a.binary, self.env, "SELECT count(*), sum(id), sum(k) FROM t",
                        self.a.workers, folder=folder)[0]
        return tuple(map(int, result.stdout.splitlines()[1].split(",")))

    def large_input(self):
        source = "s3://bucket/large"
        insert = """INSERT INTO t SELECT (hash(i)%9223372036854775807)::BIGINT,
            (hash(i+2000000)%9223372036854775807)::BIGINT FROM range({},{}) r(i)"""
        ddl = ["CREATE TABLE t(id BIGINT,k BIGINT)", insert.format(0, 600000), insert.format(600000, 1200000)]
        invoke(self.a.binary, self.env, ";".join(ddl), self.a.workers, folder=source)
        return f"CREATE TABLE t AS SELECT id,k FROM '{source}/t/metadata/v3.metadata.json'", self.totals(source)

    def check_large(self, expected):
        if expected != self.totals(self.folder):
            raise RuntimeError("multipart count or sums differ")
        if self.a.pyiceberg:
            rows = self.iceberg_rows(self.key)
            actual = (len(rows), sum(rows["id"].to_pylist()), sum(rows["k"].to_pylist()))
            if actual != expected:
                raise RuntimeError("PyIceberg multipart readback differs")
            print("ok PyIceberg", self.key, len(rows), "rows")

    def multipart(self):
        self.setup("multipart", create=True)
        self.sql, expected = self.large_input()
        other = self.collision(1200000, multipart=True)
        self.check_large(expected)
        writers = self.audit_data()
        selected = self.selected()
        if len(selected) != 2 or selected.intersection(other):
            raise RuntimeError(f"wrong multipart files {selected}")
        if writers != {"worker0", "worker1"}:
            raise RuntimeError("both workers must perform uploads")
        with self.store.lock:
            for key in selected:
                parts = [op for op in self.store.audit if op.key == key and op.method == "PUT"
                         and "partNumber=" in op.query and op.status == 200]
                if len(parts) < 2:
                    raise RuntimeError(f"multipart path not exercised {key}")
            size = sum(len(self.store.objects[key]) for key in selected)
        print("ok multipart completion conflict, abort and retry,", size,
              "bytes uploaded by two workers, no coordinator data transfer, 1200000 rows")

    def compare(self, baseline):
        sql, expected = self.large_input()
        print("Same input count and sums", expected)
        print("mode actor path HEAD GET PUT POST GET_bytes PUT_bytes")
        for mode, binary in (("staged", baseline), ("direct", self.a.binary)):
            self.a.binary = binary
            with self.cluster(write_root=WAREHOUSE if mode == "direct" else None):
                self.setup(mode, create=True)
                self.sql = sql
                first = len(self.store.audit)
                self.run(rows=1200000)
                with self.store.lock:
                    audit = self.store.audit[first:]
                    files = [key for key in self.store.objects if key.startswith(self.data)]
                    size = sum(len(self.store.objects[key]) for key in files)
                self.check_large(expected)
                if len(files) != 2 or len(self.tasks) != 2:
                    raise RuntimeError(f"expected one Parquet file per task {files} {self.tasks}")
                if mode == "direct" and self.audit_data() != {"worker0", "worker1"}:
                    raise RuntimeError("both workers must upload")
                requests, sizes = Counter(), Counter()
                for op in audit:
                    if not op.key.endswith(".parquet"):
                        continue
                    kind = "final" if op.key.startswith(self.data) else (
                        "exchange" if op.key.startswith(self.prefix + "/") else "input")
                    requests[op.actor, kind, op.method] += 1
                    sizes[op.actor, kind, op.method] += op.payload
                for actor in ("coordinator", "worker0", "worker1"):
                    for kind in ("input", "exchange", "final"):
                        print(mode, actor, kind,
                              *(requests[actor, kind, m] for m in ("HEAD", "GET", "PUT", "POST")),
                              sizes[actor, kind, "GET"], sizes[actor, kind, "PUT"])
                moved = sum(n for (actor, kind, _), n in sizes.items() if actor == "coordinator" and kind != "input")
                if (mode == "direct") != (moved == 0):
                    raise RuntimeError(f"unexpected coordinator traffic for {mode}")
                print("ok", mode, "final bytes", size, "coordinator exchange + final Parquet bytes", moved)

    def exercise(self):
        self.grant("missing", None)
        self.grant("sibling", WAREHOUSE + "/sib")
        with self.cluster():
            self.denied()
            self.lose_reply()
            self.corrupt_inventory()
            self.setup("collision", create=True)
            self.verify(self.collision(4000))
            print("ok conditional single PUT protected concurrent files")
            self.multipart()
            self.lose_worker()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--compare", type=Path, help="compare clean CTAS requests to a staging build")
    parser.add_argument("--pyiceberg", action="store_true")
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    if args.pyiceberg and Path(sys.path[0]).resolve() == Path(__file__).resolve().parent:
        sys.path.pop(0)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "ICEBERG_", "ICEBLOOD_", "OTEL_"))}
    with reap_engines(), object_store() as store, tempfile.TemporaryDirectory() as tmp:
        test = DirectWrites(args, Path(tmp).resolve(), store, store.env(env), True)
        if args.compare:
            test.compare(args.compare.resolve(strict=True))
        else:
            test.exercise()
