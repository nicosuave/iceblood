#!/usr/bin/env python3
"""Kill maintenance of a table on S3 while it removes files, and go on with the table.

    python3 tests/maintenance/s3_killed.py ./iceblood

Uses the S3 server of tests/benchmark, on this machine. Maintenance has to work again at once, whether the table has had
durable writes or not, and DROP TABLE must leave nothing behind.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmark"))
from distributed_object_store import object_store

EXPIRE = "CALL expire_snapshots('t', older_than => TIMESTAMP '2100-01-01', retain_last => 1)"
ORPHANS = "CALL remove_orphan_files('t')"
IDLE = {"nonce": "0" * 36, "owner": "", "issuer": "", "delayed": "", "delayed_at": 0, "sweeps": []}


class Table:
    def __init__(self, binary, store, folder, env):
        self.binary, self.store, self.folder, self.env = binary, store, folder, env
        self.at = folder + "/t/"

    def argv(self, sql):
        return [self.binary, "--no-init", "--workers", "2", "--folder", self.folder, sql]

    def run(self, sql, fails=None):
        p = subprocess.run(self.argv(sql), capture_output=True, text=True, env=self.env, timeout=60)
        if fails is None and p.returncode or fails is not None and (p.returncode == 0 or fails not in p.stderr):
            sys.exit(f"{sql}: expected {fails or 'success'}, got {p.returncode} {p.stdout} {p.stderr}")
        return p.stdout

    def killed(self, sql):
        p = subprocess.Popen(self.argv(sql), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=self.env)
        keys = []

        def stop(actor, key, params):
            keys.append(key)
            p.kill()
            time.sleep(0.2)

        self.store.before_delete = stop
        try:
            p.communicate(timeout=60)
        finally:
            self.store.before_delete = None
        if not keys or p.returncode != -9:
            sys.exit(f"{sql} removed nothing or wasn't killed")

    def objects(self):
        return [k for k in self.store.objects if k.startswith(self.at)]

    def guard(self):
        return next((k for k in self.objects() if k.endswith(".iceblood-lifecycle")), None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    binary = str(Path(parser.parse_args().binary).resolve(strict=True))
    base = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "ICEBERG_", "ICEBLOOD_", "OTEL_"))}
    with object_store() as store:
        env = dict(store.env(base), AWS_ALLOW_HTTP="true")
        for durable in (False, True):
            t = Table(binary, store, f"s3://bucket/{'durable' if durable else 'plain'}", env)
            t.run("create table t(a int)")
            key = t.at + ".iceblood-lifecycle"
            if durable:
                store.objects[key] = json.dumps(IDLE, separators=(",", ":")).encode()
            for _ in range(3):
                t.run("insert into t select * from range(10)")
            t.killed(EXPIRE)
            if not durable and t.guard():
                sys.exit("expiry wrote a guard for a table without durable writes")
            t.run("insert into t values (1)")
            t.run(EXPIRE)
            t.run(ORPHANS)
            if durable:
                g = json.loads(store.objects[key])
                if g["owner"] or len(g["sweeps"]) != 1:
                    sys.exit(f"unexpected guard after a killed expiry: {g}")
                # What a pending durable write has left still keeps maintenance out.
                kept = store.objects[key]
                store.objects[key] = json.dumps(dict(g, owner="write/q/x"), separators=(",", ":")).encode()
                t.run(EXPIRE, "durable write is pending")
                store.objects[key] = kept
            if t.run("select count(*) from t").split()[-1] != "31":
                sys.exit("rows were lost")
            t.run("drop table t")
            if t.objects():
                sys.exit(f"DROP left {t.objects()}")
            t.run("create table t(a int)")
            t.run("drop table t")
            print("ok", "durable" if durable else "plain")


if __name__ == "__main__":
    main()
