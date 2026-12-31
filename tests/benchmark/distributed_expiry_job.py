#!/usr/bin/env python3
"""Verify scheduled S3 cleanup without live workers or client queries."""
import argparse
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading

from distributed import invoke, reap_engines
from distributed_expiry import Exchange, expired, storage


def exercise(a, directory):
    with storage(False) as (env, store):
        root = "s3://bucket/scheduled-" + secrets.token_hex(8)
        base = root + "/recovery"
        invoke(a.binary, env, """CREATE TABLE t(k BIGINT);
            INSERT INTO t SELECT i%6000 FROM range(0,12000) t(i);
            INSERT INTO t SELECT i%6000 FROM range(12000,24000) t(i)""", a.workers, folder=root + "/input")
        sql = f"SELECT k,count(*) n FROM '{root}/input/t/metadata/v3.metadata.json' GROUP BY k ORDER BY k"
        cmd = [a.binary, "--workers", "2", "--memory", "256", "--cleanup-abandoned", "--recovery-store", base]

        def sweep(*extra, expected=0):
            r = subprocess.run([*cmd, *extra], env=env, capture_output=True, timeout=40, text=True)
            if r.returncode != expected or r.stdout:
                raise RuntimeError(f"scheduled cleanup returned {r.returncode}: {r.stdout[:100]} {r.stderr}")
            return r.stderr

        if a.previous:
            current = a.binary
            a.binary = a.previous.resolve(strict=True)
            old = Exchange(a, directory, store, env, base, sql)
            before = old.crash(ms=None)
            old.age(365 * 86400)
            a.binary = current
            # Even a stray discovery marker cannot opt in a pre-policy journal.
            with store.lock:
                store.put(f"{base}/active/{old.uid}", old.uid.encode(), None, "*")
            sweep()
            if old.files() != before:
                raise RuntimeError("collector changed a legacy checkpoint")
            with old.workers():
                report = old.run()
            if "durable owners: 1 restored of 2" not in report:
                raise RuntimeError("old checkpoints were not reused")
            old.replay()
            print("ok pre-policy checkpoints survived a year of simulated inactivity and recovered on upgrade")

        q = Exchange(a, directory, store, env, base, sql)
        saved = q.crash()
        q.age()
        start = len(store.audit)
        for args in [("SELECT 1",), ("--abandon-after-ms", "1000"), ("--safe-mode",),
                     ("--result-retention-ms", "1000"), ("--result-retention-ms", "0"),
                     ("--durable-id", q.uid), ("--recovery-store", "s3://bucket")]:
            sweep(*args, expected=2)
        if len(store.audit) != start:
            raise RuntimeError("rejected maintenance option reached the store")
        print("ok scheduler refuses SQL, age overrides, safe mode, query IDs and unrestricted buckets")

        # A foreign copy has a valid checksum but a different bound recovery root.
        foreign = secrets.token_hex(16)
        other = f"{base}/iceblood-exchange-{foreign}"
        marker = f"{base}/active/{foreign}"
        with store.lock:
            store.put(marker, foreign.encode(), None, "*")
            store.put(other + "/head", saved[q.head], None, "*")
            store.modified[other + "/head"] -= 3600
        run = next(k for k in saved if k.endswith(".parquet"))
        store.deny = lambda actor, method, key: method == "DELETE" and key == run
        try:
            log = sweep(expected=1)
            if ("2 deferred" not in log or store.objects[other + "/head"] != saved[q.head]
                    or q.files().get(run) != saved[run] or not expired(q.files()[q.head])):
                raise RuntimeError(f"expected two isolated deferrals: {log}")
        finally:
            store.deny = None
            store.objects.pop(marker)
        sweep()
        q.collected()
        print("ok scheduler reports incomplete work, rejects a copied head and retries denied deletes")

        q.age(90000)
        sweep()
        cold = f"{base}/expired/{q.uid[:2]}/{q.uid}"
        if cold not in store.objects or f"{base}/active/{q.uid}" in store.objects:
            raise RuntimeError("failed to archive expired query")
        with store.lock:
            store.put(run, saved[run], None, "*")
        sweep()
        q.collected()
        print("ok full archive scan collects a late upload with every worker offline")

        rival = Exchange(a, directory, store, env, base, sql)
        rival.crash()
        rival.age()
        gate = threading.Barrier(2)

        def simultaneous(key, body):
            if key == rival.head and expired(body):
                gate.wait(timeout=15)

        store.before_put = simultaneous
        offset = len(store.audit)
        try:
            with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as first:
                sweep()
                out, log = first.communicate(timeout=30)
                if first.returncode or out:
                    raise RuntimeError(f"failed parallel sweeper: {log}")
        finally:
            store.before_put = None
        commits = [op.status for op in store.audit[offset:] if op.key == rival.head and op.method == "PUT"]
        if sorted(commits) != [200, 412]:
            raise RuntimeError(f"expected exactly one conditional winner: {commits}")
        rival.collected()
        print("ok concurrent scheduled sweeps race on one tombstone and only the winner collects")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--previous", type=Path, help="also recover a query from the previous release")
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers, args.lease_ms, args.temp_only = 4, 1000, True
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        exercise(args, Path(folder).resolve())
