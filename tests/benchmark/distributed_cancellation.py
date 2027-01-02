#!/usr/bin/env python3
"""Interrupt a real durable coordinator while the last producer response is held."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import secrets
import signal
import subprocess
import tempfile

from distributed import invoke, reap_engines, server, snapshot
from distributed_coordinator_loss import Barrier, wait_for
from distributed_object_recovery import storage
from distributed_stream import gateway


def check(a, folder):
    with storage(False) as (env, store), ExitStack() as stack:
        token = secrets.token_hex(24)
        client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
        shared = folder / "shared"
        shared.mkdir(mode=0o700)
        prefix = "s3://bucket/cancel-" + secrets.token_hex(8)
        invoke(a.binary, env, """create table t(k bigint);
            insert into t select i%6000 from range(12000) r(i);
            insert into t select i%6000 from range(12000,24000) r(i)""", 4, folder=folder)
        sql = f"select k,count(*) from {snapshot(folder)} group by k order by k"
        expected = invoke(a.binary, env, sql, 4)[0].stdout.encode()
        hosts = [stack.enter_context(server(a, dict(env, ICEBLOOD_TOKEN=token),
                                           extra=["--exchange-root", shared, "--recovery-store", prefix]))
                 for _ in range(2)]
        for backend in ("shared", "object"):
            for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGKILL):
                uid = secrets.token_hex(16)
                gate = Barrier("producer")
                with ExitStack() as peers:
                    urls = [peers.enter_context(gateway(url.removeprefix("http://"), i, shared, cut=gate.observe))
                            for i, (url, _) in enumerate(hosts)]
                    flags = [] if backend == "shared" else ["--recovery-store", prefix, "--lease-ms", "1000"]
                    if backend == "object" and sig == signal.SIGINT:
                        flags.extend(["--abandon-after-ms", "0"])
                    cmd = [a.binary, "--no-init", "--workers", "4", "--memory", "512", "--stats",
                           "--exchange-dir", shared, "--worker-writes", "--typed-fragments",
                           "--durable-id", uid, "--distributed", ",".join(urls), *flags, sql]
                    with subprocess.Popen(cmd, env=client, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                        try:
                            wait_for(proc, gate.reached.is_set, "producer receipt")
                            proc.send_signal(sig)
                            out, log = proc.communicate(timeout=16)
                            if out or proc.returncode not in (-sig, 128 + sig):
                                raise RuntimeError(f"unexpected {sig.name} exit {proc.returncode} {log!r}")
                        finally:
                            gate.release.set()
                            if proc.poll() is None:
                                proc.kill()
                    tasks = len(gate.tasks)
                    resumed = subprocess.run(cmd, env=client, capture_output=True, timeout=45)
                    if sig in (signal.SIGINT, signal.SIGTERM):
                        if (resumed.returncode <= 0 or resumed.stdout or len(gate.tasks) != tasks
                                or b"durable query cancelled" not in resumed.stderr):
                            raise RuntimeError(f"cancel did not fence {backend}: {log!r} {resumed.stderr!r}")
                        other = subprocess.run([*cmd[:-1], sql + " limit 1"], env=client, capture_output=True, timeout=30)
                        if other.returncode <= 0 or other.stdout or b"request mismatch" not in other.stderr:
                            raise RuntimeError(f"cancelled ID lost original binding: {other.stderr!r}")
                        if backend == "object":
                            root = f"{prefix}/iceblood-exchange-{uid}/"
                            subprocess.run([a.binary, "--cleanup-abandoned", "--recovery-store", prefix,
                                            "--workers", "2", "--memory", "256"], env=client, check=True, timeout=45)
                            with store.lock:
                                kept = {k for k in store.objects if k.startswith(root)}
                            if kept != {root + "head"}:
                                raise RuntimeError(f"cancelled exchange retained scratch: {kept}")
                    elif resumed.returncode or resumed.stdout != expected:
                        raise RuntimeError(f"disconnect could not resume {backend}: {log!r} {resumed.stderr!r}")
                    print("ok", backend, sig.name, "cancelled" if resumed.returncode else "resumed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp).resolve())
