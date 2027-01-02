#!/usr/bin/env python3
"""Kill a worker and its engines, then finish only the missing shared tasks.

    python3 tests/benchmark/distributed_worker_loss.py ./iceblood

Linux with procfs and pidfds. Only the fixture server and its child engines are stopped.
"""
import argparse
from collections import Counter
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import tempfile

from distributed import engines, reap_engines, server
from distributed_chain_tests import fixture
from distributed_stream import MARKER, gateway


def stop_worker(pid):
    # Each engine owns a separate process group. Pin its process identity
    # before killing the front so PID reuse cannot target unrelated work.
    with ExitStack() as stack:
        refs = []
        children = engines(pid)
        if children == "unavailable":
            raise RuntimeError(f"no engine under server {pid}")
        for child in children.split(","):
            fd = os.pidfd_open(int(child))
            stack.callback(os.close, fd)
            if f"PPid:\t{pid}\n" not in Path(f"/proc/{child}/status").read_text():
                raise RuntimeError("unexpected worker process")
            refs.append(fd)
        os.kill(pid, signal.SIGKILL)
        for fd in refs:
            try:
                signal.pidfd_send_signal(fd, signal.SIGKILL)
            except ProcessLookupError:
                pass  # The engine already exited with its front.
    return pid, children


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    table = fixture(a, env, folder)
    root = folder / "shared"
    root.mkdir(mode=0o700)
    cmd = [a.binary, "--no-init", "--stats", "--workers", "2", "--memory", "512"]
    groups = f"SELECT k,x,count(*) AS n FROM {table} GROUP BY k,x"
    group = groups + " ORDER BY k,x"
    chain = f"""SELECT k,x,n,row_number() OVER (PARTITION BY x,k ORDER BY n) AS rn
                FROM ({groups}) g ORDER BY k,x"""
    gather = f"SELECT sum(z),min(k),max(x) FROM {table} WHERE y<64"

    def attempt(name, sql, fault, *, workers=2, disabled=False):
        reference = subprocess.run([*cmd, sql], capture_output=True, env=env, check=True, timeout=90)
        completed, deaths, lost = [], [], []

        def observe(worker, path, body, headers):
            if path != "/v1/query":
                return False
            kind = "gather" if sql == gather else "owner"
            if body.startswith(MARKER):
                plan = json.loads(body[len(MARKER):])
                kind = "relay" if plan.get("relay") else "producer"
            completed.append((worker, kind, body, headers["Iceblood-Query-Id"]))
            if worker == 0 and kind == fault and not lost:
                # The worker has finished, but its last IPC frame has not yet
                # reached the coordinator. Even the partial owner must be discarded.
                lost.append(body)
                deaths.append(stop_worker(hosts[0][1]))
                return True
            return False

        with ExitStack() as stack:
            hosts = [stack.enter_context(server(a, host, extra=["--exchange-root", root]))
                     for _ in range(workers)]
            urls = [stack.enter_context(gateway(url.removeprefix("http://"), i, root, cut=observe))
                    for i, (url, _) in enumerate(hosts)]
            if fault in ("preflight", "all"):
                # More dead peers than the retry budget must still leave every logical task runnable.
                for i in range(workers if fault == "all" else workers - 1):
                    deaths.append(stop_worker(hosts[i][1]))
                    urls[i] = hosts[i][0]
            flags = ["--distributed", ",".join(urls), "--exchange-dir", root,
                     "--worker-writes", "--typed-fragments"]
            if not disabled:
                flags.append("--retry-exchange")
            if sql == chain:
                flags.extend(["--distributed-chains", "--reuse-partitions"])
            run = subprocess.run([*cmd, *flags, sql], capture_output=True, env=client, timeout=90)
        log = run.stderr.decode(errors="replace")
        counts = Counter(kind for _, kind, _, _ in completed)
        if not deaths or any(root.iterdir()) or len({qid for _, _, _, qid in completed}) != len(completed):
            raise RuntimeError(f"{name} missing failure, leaked files or repeated attempt ID {counts}\n{log}")
        if disabled or fault == "all":
            if not run.returncode or run.stdout or (fault == "all" and completed):
                raise RuntimeError(f"{name} unsafe result {counts}\n{log}")
            print("ok", name, deaths, "no publication")
            return
        if run.returncode or run.stdout != reference.stdout:
            raise RuntimeError(f"{name} status {run.returncode} or rows differ {counts}\n{log}")
        expected = Counter(gather=workers) if sql == gather else Counter(producer=workers, owner=workers)
        if sql == chain:
            expected["relay"] = workers
        if lost:
            expected[fault] += 1
            attempts = [worker for worker, _, body, _ in completed if body == lost[0]]
            if attempts != [0, 1]:
                raise RuntimeError(f"{name} did not repeat the same task on a surviving worker: {attempts}")
        if fault == "preflight":
            if any(worker != workers - 1 for worker, *_ in completed) or ", 0 retries" not in log:
                raise RuntimeError(f"{name} dispatched to a failed peer after discovery\n{log}")
            stages = ("producer", "relay") if sql == chain else ("producer",)
            for kind in stages:
                requests = [json.loads(body[len(MARKER):]) for _, stage, body, _ in completed if stage == kind]
                if (sorted(req["index"] for req in requests) != list(range(workers))
                        or any(req["owners"] != workers for req in requests)
                        or (kind == "relay" and any(req["relay"]["owner"] != req["index"]
                                                   or not req.get("retain") for req in requests))):
                    raise RuntimeError(f"{name} changed logical {kind} assignment")
        if counts != expected:
            raise RuntimeError(f"{name} repeated unrelated work {counts} expected {expected}\n{log}")
        print("ok", name, deaths, dict(counts), len(run.stdout.splitlines())-1, "rows")

    attempt("disabled", group, "producer", disabled=True)
    attempt("producer", group, "producer")
    attempt("owner", group, "owner")
    attempt("intermediate owner", chain, "relay")
    attempt("gather", gather, "gather")
    attempt("two dead peers at preflight", group, "preflight", workers=3)
    attempt("one survivor for four retained partitions", chain, "preflight", workers=4)
    attempt("all dead", group, "all")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 2
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp).resolve())
