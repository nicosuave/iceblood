#!/usr/bin/env python3
"""Crash distributed writers on each side of the conditional Iceberg metadata PUT.

    python3 tests/benchmark/distributed_write_recovery.py ./iceblood
    python3 tests/benchmark/distributed_write_recovery.py ./iceblood --pyiceberg

Uses two real worker servers and a fault-injecting S3 endpoint. Each S3
coordinator starts with an empty scratch directory. The final case uses a
shared mount to exercise the original journal backend.
"""
import argparse
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import tempfile
import threading

from distributed import invoke, reap_engines, server, snapshot
from distributed_coordinator_loss import wait_for
from distributed_object_store import object_store
from distributed_stream import gateway, MARKER


WAREHOUSE = "s3://bucket/warehouse"


class Transactions:
    def __init__(self, a, tmp, store, env, remote):
        self.a, self.tmp, self.store, self.env, self.remote = a, tmp, store, env, remote
        token = secrets.token_hex(24)
        self.host = dict(env, ICEBLOOD_TOKEN=token)
        self.client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
        if remote:
            self.client["AWS_ACCESS_KEY_ID"] = "coordinator"
        self.prefix = "s3://bucket/checkpoints"
        self.shared = tmp / "shared"
        self.shared.mkdir(exist_ok=True)
        src = "s3://bucket/input" if remote else tmp / "input"
        if not remote:
            src.mkdir()
        invoke(a.binary, env, """CREATE TABLE t (id BIGINT,k BIGINT);
            INSERT INTO t SELECT i,i%5 FROM range(3000) r(i);
            INSERT INTO t SELECT i+3000,i%5 FROM range(3000) r(i)""", a.workers, folder=src)
        table = f"'{src}/t/metadata/v3.metadata.json'" if remote else snapshot(src)
        self.select = f"SELECT id,k FROM {table} WHERE id%3<>1"
        self.expected = invoke(a.binary, env, self.select + " ORDER BY 1", a.workers)[0].stdout
        self.tasks = []
        self.pause = False
        self.held = threading.Event()
        self.resume = threading.Event()

    def observe(self, worker, path, body, headers):
        if path == "/v1/query" and body.startswith(MARKER):
            sink = bool(json.loads(body[len(MARKER):]).get("table_sink"))
            self.tasks.append((sink, headers["Iceblood-Query-Id"]))
            if self.pause and sink and sum(writer for writer, _ in self.tasks) == 2:
                self.held.set()
                self.resume.wait(45)
        return False

    @contextmanager
    def cluster(self, write_root=WAREHOUSE):
        self.urls, self.pids = [], []
        with ExitStack() as stack:
            for i in range(2):
                scratch = self.tmp / f"worker-{i}" if self.remote else self.shared
                scratch.mkdir(exist_ok=True)
                opts = ["--exchange-root", scratch]
                host = self.host.copy()
                if self.remote:
                    host["AWS_ACCESS_KEY_ID"] = f"worker{i}"
                    opts.extend(["--recovery-store", self.prefix])
                    if write_root:
                        opts.extend(["--write-root", write_root])
                url, pid = stack.enter_context(server(self.a, host, extra=opts))
                self.pids.append(pid)
                self.urls.append(stack.enter_context(gateway(url.removeprefix("http://"), i, scratch, cut=self.observe)))
            try:
                yield
            finally:
                self.resume.set()

    def setup(self, name, create=False, partitioned=False, empty=False):
        self.id = secrets.token_hex(16)
        self.folder = f"{WAREHOUSE}/{name}" if self.remote else self.tmp / name
        if not self.remote:
            self.folder.mkdir()
        self.tasks.clear()
        self.create = create
        self.partitioned = partitioned
        self.committed = None
        self.sql = ("CREATE TABLE t AS " if create else "INSERT INTO t ") + self.select
        if empty:
            self.sql += " AND id%3=1"
        if not create:
            ddl = "CREATE TABLE t(id BIGINT,k BIGINT)" + (" PARTITIONED BY (k)" if partitioned else "")
            invoke(self.a.binary, self.env, ddl, self.a.workers, folder=self.folder)
        self.key = f"{self.folder}/t/metadata/v{1 if create else 2}.metadata.json"
        self.data = f"{self.folder}/t/data/"

    @contextmanager
    def coordinator(self, *, sql=None, uid=None, folder=None):
        with tempfile.TemporaryDirectory(dir=self.tmp) as scratch:
            args = [self.a.binary, "--no-init", "--memory", "512", "--workers", "4",
                    "--distributed", ",".join(self.urls), "--worker-writes", "--distributed-writes",
                    "--typed-fragments", "--native-fragments", "--durable-id", uid or self.id,
                    "--folder", folder or self.folder, "--exchange-dir", scratch if self.remote else self.shared]
            if self.remote:
                args.extend(["--recovery-store", self.prefix, "--lease-ms", "1500"])
            p = subprocess.Popen([*args, sql or self.sql], env=self.client,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                yield p
            finally:
                if p.poll() is None:
                    p.kill()
                    p.communicate(timeout=10)

    def run(self, fail=False, rows=4000, **kw):
        with self.coordinator(**kw) as p:
            out, err = p.communicate(timeout=60)
            self.stderr = err.decode()
            if fail:
                if p.returncode <= 0 or out:
                    raise RuntimeError(f"failure expected, got {p.returncode} {out!r} {err.decode()}")
                if isinstance(fail, str) and fail not in err.decode():
                    raise RuntimeError(f"expected {fail!r}, got {err.decode()}")
            elif p.returncode or out.decode().splitlines() != ["Count", str(rows)]:
                raise RuntimeError(f"wrong count {out!r}, exit {p.returncode}: {err.decode()}")
            return out

    def check(self, extra=False, empty=False):
        read = invoke(self.a.binary, self.env, "SELECT id,k FROM t ORDER BY 1", self.a.workers, folder=self.folder)[0]
        expected = self.expected.splitlines()[0] + "\n" if empty else self.expected
        if extra:
            expected += "99999,3\n"
        if read.stdout != expected:
            raise RuntimeError("snapshot readback mismatch or duplicate append")
        if self.remote:
            self.audit_data(empty)
            with self.store.lock:
                versions = [v for k, v in self.store.objects.items()
                            if k.startswith(f"{self.folder}/t/metadata/v") and k.endswith(".metadata.json")]
                writes = [x for x in self.store.calls if x[:3] == ("PUT", self.key, 200)]
            if len(writes) != 1 or writes[0][4] != "*":
                raise RuntimeError(f"metadata did not publish exactly once with create-only CAS {writes}")
        else:
            versions = [p.read_bytes() for p in (self.folder / "t/metadata").glob("v*.metadata.json")]
        if len(versions) != (1 if self.create else 2) + int(extra):
            raise RuntimeError(f"unexpected number of metadata versions {len(versions)}")
        snaps = max((json.loads(v)["snapshots"] for v in versions), key=len)
        if sum(s["summary"].get("iceblood.exchange-id") == self.id for s in snaps) != 1:
            raise RuntimeError("missing or duplicate snapshot identity")
        if self.a.pyiceberg:
            metadata = f"{self.folder}/t/metadata/v{len(versions)}.metadata.json"
            rows = self.iceberg_rows(metadata)
            actual = sorted(zip(rows["id"].to_pylist(), rows["k"].to_pylist()))
            if actual != [tuple(map(int, line.split(","))) for line in expected.splitlines()[1:]]:
                raise RuntimeError("independent PyIceberg readback failed")
            print("ok PyIceberg", metadata, len(actual), "rows")

    def iceberg_rows(self, metadata):
        from pyiceberg.table import StaticTable
        opts = {"s3.endpoint": self.env["AWS_ENDPOINT_URL"], "s3.region": "us-east-1",
                "s3.access-key-id": "test", "s3.secret-access-key": "test"} if self.remote else {}
        scan = StaticTable.from_metadata(metadata, opts).scan()
        if self.remote:
            planned = {task.file.file_path for task in scan.plan_files()
                       if task.file.file_path.startswith(f"{self.data}iceblood-{self.id}-")}
            if planned != self.selected():
                raise RuntimeError(f"PyIceberg planned different committed files {planned} {self.selected()}")
        return scan.to_arrow()

    def selected(self):
        # The scan may prefetch orphan files. Use snapshot membership for winners.
        if self.committed is None:
            result = invoke(self.a.binary, self.env, "SELECT file_path FROM t.data_files",
                            self.a.workers, folder=self.folder)[0]
            self.committed = {key for key in result.stdout.splitlines()[1:]
                              if key.startswith(f"{self.data}iceblood-{self.id}-")}
        return self.committed

    def audit_data(self, empty=False):
        with self.store.lock:
            calls = self.store.audit.copy()
        root = f"{self.prefix}/iceblood-exchange-{self.id}/"
        selected = self.selected()
        commit = next((i for i, op in enumerate(calls) if op.method == "PUT" and op.key == self.key
                       and op.actor == "coordinator" and op.status == 200), None)
        if commit is None:
            raise RuntimeError("metadata publication missing from coordinator traffic")
        published, verified = {}, set()
        heads = deletes = 0
        for i, op in enumerate(calls):
            if op.actor == "test":
                continue
            if op.actor.startswith("worker") and op.key.startswith(WAREHOUSE) and "/metadata/" in op.key:
                if op.method not in ("GET", "HEAD"):
                    raise RuntimeError(f"worker changed table metadata {op}")
            if op.copy or (not self.partitioned and op.key.startswith(root) and op.key.endswith(".parquet")):
                raise RuntimeError(f"unexpected copy or exchange Parquet staging {op}")
            if not op.key.startswith(self.data):
                continue
            if op.actor == "coordinator":
                if op.method == "DELETE":
                    if i <= commit or op.key in selected or not op.key.startswith(f"{self.data}iceblood-{self.id}-"):
                        raise RuntimeError(f"cleanup outside the abandoned attempt set {op}")
                    if not op.query and (not op.match or op.match == "*" or op.key not in published):
                        raise RuntimeError(f"unsafe final object deletion {op}")
                    deletes += 1
                    continue
                if op.method != "HEAD":
                    raise RuntimeError(f"coordinator transferred final data {op}")
                heads += 1
                if i < commit and op.status == 200 and op.key in published:
                    verified.add(op.key)
            elif op.actor not in ("worker0", "worker1") or (op.method == "DELETE" and not op.query):
                raise RuntimeError(f"unexpected data file operation {op}")
            elif ((op.method == "PUT" and not op.query) or
                  (op.method == "POST" and "uploadId=" in op.query)):
                if op.create != "*":
                    raise RuntimeError(f"unconditional upload {op}")
                if op.status == 200:
                    if op.key in published:
                        raise RuntimeError(f"reused final data file {op}")
                    published[op.key] = op.actor
        if (empty and published) or (not empty and not selected) or not selected.issubset(verified):
            raise RuntimeError(f"unverified files {selected - verified}, uploads {published}")
        writers = {published[key] for key in selected}
        print(f"audit {self.folder} worker uploads={len(published)} selected={len(selected)} "
              f"writers={len(writers)} coordinator data HEADs={heads} cleanup requests={deletes} "
              "data transfers=0 metadata commits=1")
        return writers

    def interrupted(self, phase):
        reached, release = threading.Event(), threading.Event()
        bodies = []

        def hold(key, body):
            if key == self.key:
                bodies.append(body)
                if len(bodies) == 1:
                    reached.set()
                    release.wait(45)

        before = phase != "after"
        self.store.before_put = hold if before else None
        self.store.after_put = None if before else hold
        source = "s3://bucket/input/t/metadata/v3.metadata.json"
        hidden = None
        try:
            with self.coordinator() as p:
                wait_for(p, reached.is_set, f"{phase} metadata PUT")
                p.kill()
                if p.communicate(timeout=10)[0] or p.returncode != -9:
                    raise RuntimeError("killed writer returned partial output")
            before_tasks = self.tasks.copy()
            if not before_tasks:
                raise RuntimeError("writer never distributed")
            if phase == "before":
                # Recovery of a sealed decision needs no query inputs.
                with self.store.lock:
                    hidden = self.store.objects.pop(source)
            if phase in ("after", "conflict"):
                invoke(self.a.binary, self.env, "INSERT INTO t VALUES(99999,3)", self.a.workers, folder=self.folder)
            if phase == "conflict":
                self.run(fail=True)
                release.set()
                target = invoke(self.a.binary, self.env, "SELECT id,k FROM t", self.a.workers, folder=self.folder)[0]
                if target.stdout.splitlines()[1:] != ["99999,3"]:
                    raise RuntimeError("rebased on a competing commit")
            else:
                out = self.run()
                release.set()
                if before and (len(bodies) != 2 or bodies[0] != bodies[1]):
                    raise RuntimeError("retry did not issue the exact prepared document")
                if self.run() != out:
                    raise RuntimeError("duplicate result changed")
                self.check(extra=not before)
            if before_tasks != self.tasks:
                raise RuntimeError("recomputed committed writer output")
            print("ok", phase, "metadata PUT, no repeated worker tasks", len(before_tasks))
        finally:
            if hidden is not None:
                with self.store.lock:
                    self.store.objects[source] = hidden
            release.set()
            self.store.before_put = self.store.after_put = None

    def stale_leader(self):
        reached, release = threading.Event(), threading.Event()
        bodies = []

        def hold(key, body):
            if key == self.key:
                bodies.append(body)
                if len(bodies) == 1:
                    reached.set()
                    release.wait(45)

        self.store.before_put = hold
        try:
            with self.coordinator() as p:
                wait_for(p, reached.is_set, "paused leader before metadata publication")
                p.send_signal(signal.SIGSTOP)
                before_tasks = self.tasks.copy()
                self.run()
                release.set()
                p.send_signal(signal.SIGCONT)
                out, log = p.communicate(timeout=30)
                if p.returncode <= 0 or out or b"stale exchange leader" not in log:
                    raise RuntimeError(f"stale leader was not fenced {out!r} {log.decode()}")
                if len(bodies) != 2 or bodies[0] != bodies[1] or self.tasks != before_tasks:
                    raise RuntimeError("leaders disagreed on a prepared append")
            self.check()
            print("ok resumed stale leader fenced, identical conditional PUT, one snapshot")
        finally:
            self.store.before_put = None
            release.set()

    def damaged_candidate(self):
        ready, release = threading.Event(), threading.Event()
        head = f"{self.prefix}/iceblood-exchange-{self.id}/head"

        def hold(key, body):
            if key == head and any(r["name"] == "write-decision" for r in json.loads(body)["records"]):
                ready.set()
                release.wait(45)

        self.store.after_put = hold
        try:
            with self.coordinator() as p:
                wait_for(p, ready.is_set, "decision before metadata publication")
                p.kill()
                if p.communicate(timeout=10)[0] or p.returncode != -9:
                    raise RuntimeError("output before write decision acknowledgement")
        finally:
            self.store.after_put = None
            release.set()
        with self.store.lock:
            data = next(k for k in self.store.objects if k.startswith(f"{self.folder}/t/data/"))
            original = self.store.objects.pop(data)
        before_tasks = self.tasks.copy()
        try:
            self.run(fail="durable write dependency changed")
            with self.store.lock:
                if self.key in self.store.objects:
                    raise RuntimeError("committed a missing dependency")
                self.store.objects[data] = bytes([original[0] ^ 1]) + original[1:]
            self.run(fail="durable write dependency changed")
            with self.store.lock:
                if self.key in self.store.objects:
                    raise RuntimeError("committed a damaged dependency")
        finally:
            with self.store.lock:
                self.store.objects[data] = original
        self.run()
        self.check()
        if before_tasks != self.tasks:
            raise RuntimeError("recomputed the sealed decision")
        print("ok missing and damaged final file refused, repaired candidate published without rewriting data")

    def damaged_upload(self):
        damaged = []

        def change_data(key, body):
            if not damaged and key.startswith(f"{self.folder}/t/data/") and key.endswith(".parquet"):
                with self.store.lock:
                    damaged.append(key)
                    self.store.objects[key] = bytes([body[0] ^ 1]) + body[1:]

        self.store.after_put = change_data
        try:
            self.run(fail=True)
            with self.store.lock:
                if not damaged or self.key in self.store.objects:
                    raise RuntimeError("corrupt worker file accepted")
        finally:
            self.store.after_put = None
        self.run()
        self.check()
        print("ok corrupt upload refused before decision, retry produced one snapshot")

    def writer_loss(self, conflict=False):
        self.held.clear()
        self.resume.clear()
        self.pause = True
        with self.coordinator() as p:
            wait_for(p, self.held.is_set, "second writer")
            journal = self.shared / f"iceblood-exchange-{self.id}"

            def first_checkpoint():
                if not self.remote:
                    return len(list(journal.glob("producer-*.winner"))) == 1
                with self.store.lock:
                    state = self.store.objects.get(f"{self.prefix}/iceblood-exchange-{self.id}/head", b"{}")
                return sum(r["name"].endswith(".winner") for r in json.loads(state).get("records", [])) == 1

            wait_for(p, first_checkpoint, "first writer checkpoint")
            p.kill()
            if p.communicate(timeout=10)[0] or p.returncode != -9:
                raise RuntimeError("partial output before writer seal")
        self.resume.set()
        self.pause = False
        if conflict:
            invoke(self.a.binary, self.env, "INSERT INTO t VALUES(99999,3)", self.a.workers, folder=self.folder)
            self.run(fail=True)
            target = invoke(self.a.binary, self.env, "SELECT id,k FROM t", self.a.workers, folder=self.folder)[0]
            if len(self.tasks) != 2 or target.stdout.splitlines()[1:] != ["99999,3"]:
                raise RuntimeError("resumed writers after the base changed")
            print("ok changed target refused before rerunning writers")
            return
        out = self.run()
        if self.run() != out or len(self.tasks) != 3:
            raise RuntimeError(f"completed task retried after takeover {self.tasks}")
        self.check()
        print("ok", "S3" if self.remote else "shared", "writer SIGKILL, 1 restored + 1 retried, 1 snapshot")


def check(a, tmp):
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "ICEBERG_", "ICEBLOOD_", "OTEL_"))}
    if not a.shared_only:
        with object_store() as store:
            t = Transactions(a, tmp, store, store.env(clean), True)
            with t.cluster():
                t.setup("before", create=True)
                t.interrupted("before")
                t.setup("after", partitioned=True)
                t.interrupted("after")
                t.setup("conflict")
                t.interrupted("conflict")
                t.setup("stale")
                t.stale_leader()
                t.setup("damaged")
                t.damaged_candidate()
                t.setup("lost")
                store.drop = lambda key, body: key == t.key
                t.run()
                t.run()
                t.check()
                if t.key not in store.dropped:
                    raise RuntimeError("metadata ack not lost")
                print("ok lost metadata acknowledgement and duplicate submission")
                t.run(fail=True, sql=t.sql + " LIMIT 2")
                t.run(fail=True, folder="s3://bucket/different")
                t.run(fail=True, uid=secrets.token_hex(16), sql="DELETE FROM t")
                t.run(fail=True, uid=secrets.token_hex(16), sql=t.sql + " AND random()<0.5")
                t.run(fail=True, uid=secrets.token_hex(16), sql="INSERT INTO t VALUES (1,1)")
                t.check()
                print("ok changed SQL/target, mutations, volatility and ineligible fallback refused")
                t.setup("empty", create=True, empty=True)
                t.run(rows=0)
                t.run(rows=0)
                t.check(empty=True)
                print("ok empty CTAS")
                t.run(fail="S3 folder", uid=secrets.token_hex(16), folder=t.shared)
                if (t.shared / "t").exists():
                    raise RuntimeError("created local table with an S3 journal")
                print("ok local folder rejected with object recovery")
                t.setup("upload", create=True)
                t.damaged_upload()
                t.setup("worker", create=True)
                t.writer_loss()
                t.setup("changed")
                t.writer_loss(conflict=True)
    t = Transactions(a, tmp, None, clean, False)
    with t.cluster():
        t.setup("shared-target", create=True)
        t.writer_loss()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--shared-only", action="store_true")
    parser.add_argument("--pyiceberg", action="store_true", help="validate recovered rows independently with PyIceberg")
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    if args.pyiceberg and Path(sys.path[0]).resolve() == Path(__file__).resolve().parent:
        sys.path.pop(0)  # Avoid shadowing concurrent.futures with the local concurrent.py.
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp).resolve())
