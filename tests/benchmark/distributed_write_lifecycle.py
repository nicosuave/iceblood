#!/usr/bin/env python3
"""Race in-engine S3 folder maintenance with sealed distributed writes.

    python3 tests/benchmark/distributed_write_lifecycle.py ./iceblood
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import threading

from distributed import invoke, reap_engines
from distributed_coordinator_loss import wait_for
from distributed_object_store import object_store
from distributed_write_recovery import Transactions


class Lifecycle(Transactions):
    @property
    def guard(self):
        return f"{self.folder}/t/.iceblood-lifecycle"

    def statement(self, sql, reason=None):
        if reason is None:
            return invoke(self.a.binary, self.env, sql, self.a.workers, folder=self.folder)[0].stdout
        p = subprocess.run([self.a.binary, "--no-init", "--workers", "2", "--folder", self.folder, sql],
                           capture_output=True, text=True, env=self.env, timeout=20)
        if p.returncode <= 0 or p.stdout or reason not in p.stderr:
            raise RuntimeError(f"{sql} expected {reason}, got {p.returncode} {p.stdout!r} {p.stderr}")

    def block_maintenance(self):
        self.setup("pending")
        held, release = threading.Event(), threading.Event()

        def pause(key, body):
            if key == self.key:
                held.set()
                release.wait(60)

        self.store.before_put = pause
        try:
            with self.coordinator() as p:
                wait_for(p, held.is_set, "publication under the S3 guard")
                marker = self.store.objects[self.guard]
                for sql in ("CALL expire_snapshots('t')", "CALL remove_orphan_files('t')", "DROP TABLE t"):
                    self.statement(sql, "durable write is pending")
                if self.store.objects.get(self.guard) != marker or self.key in self.store.objects:
                    raise RuntimeError("maintenance modified a pending decision")
                release.set()
                out, err = p.communicate(timeout=30)
                if p.returncode or out.splitlines() != [b"Count", b"4000"]:
                    raise RuntimeError(f"writer failed after maintenance refusal {out!r} {err!r}")
        finally:
            self.store.before_put = None
            release.set()
        self.check()
        self.statement("CALL expire_snapshots('t')")
        self.statement("DROP TABLE t")
        if self.key in self.store.objects or self.guard in self.store.objects:
            raise RuntimeError("DROP left metadata or the S3 guard")
        self.run()
        if self.key in self.store.objects:
            raise RuntimeError("replay resurrected a dropped table")
        print("ok maintenance refused during publication, released after commit and DROP, replay preserved DROP")

    def delayed_conflict(self):
        self.setup("delayed-conflict")
        self.interrupted("conflict")
        self.statement("DROP TABLE t", "earlier leader may still publish")
        if self.statement("SELECT id,k FROM t").splitlines()[1:] != ["99999,3"]:
            raise RuntimeError("conflict damaged the competing snapshot")
        print("ok competing append preserved and delayed publication blocked key reuse")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    args.pyiceberg = False
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "ICEBERG_", "ICEBLOOD_", "OTEL_"))}
    with reap_engines(), tempfile.TemporaryDirectory() as tmp, object_store() as store:
        suite = Lifecycle(args, Path(tmp).resolve(), store, store.env(env), True)
        with suite.cluster():
            suite.block_maintenance()
            suite.delayed_conflict()
