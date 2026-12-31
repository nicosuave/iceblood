#!/usr/bin/env python3
"""Require an owner result before releasing a late shuffle block on two real workers.

    python3 tests/benchmark/distributed_pipeline_tests.py ./iceblood
"""
import argparse
from contextlib import ExitStack, contextmanager
import http.client
import http.server
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading

from distributed_chain_tests import cases, fixture
from distributed_exchange import paths
from distributed_stream import MARKER, addresses, exchange_table, reap_engines, worker


@contextmanager
def gateway(address, root, cut, native):
    """Observe worker zero as both a producer and an owner. Worker one connects directly."""
    seals = {}
    before_seal = {}
    late = {}
    sealed = threading.Event()
    held = threading.Event()
    consumed = threading.Event()
    receipts, errors = [], []

    class Gate(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True

        def forward(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            query = self.command == "POST" and self.path == "/v1/query"
            producer = query and body.startswith(MARKER)
            early = query and not producer and not consumed.is_set()
            seal = re.fullmatch(r"/v1/shuffle/(\w+)/seal/(\d+)/(\w+)/0/\d+/(\d+)/\d+", self.path)
            block = re.fullmatch(r"/v1/shuffle/(\w+)/block/(0)/(\w+)/0/(\d+)", self.path)

            # Hold only the first run after the seal. Native producers may
            # already have sent suffix files in descending order.
            if block and block.group(1, 2, 3) not in seals:
                before_seal.setdefault(block.group(1, 2, 3), set()).add(int(block[4]))
            if block and late.get(block.group(1, 2, 3)) == int(block[4]):
                if held.is_set() or not body.startswith(b"PAR1") or not body.endswith(b"PAR1"):
                    raise RuntimeError(f"unexpected late block {self.path}")
                held.set()
                if not consumed.wait(20):
                    raise RuntimeError("owner did not finish while the late block was withheld")
            if early:
                # Even if the coordinator is faster, only start the owner once the
                # late block is in the proxy. Require exactly both sealed file lists.
                if not held.wait(10) or not sealed.wait(10):
                    raise RuntimeError("missing late block or producer seal")
                expected = [root / f"iceblood-shuffle-{q}" / f"p{i}-{attempt}" / "runs" / f"0-{run}.parquet"
                            for (q, i, attempt), runs in seals.items() for run in range(runs)]
                if (len(seals) != 2 or min(seals.values()) == 0 or {key[1] for key in seals} != {"0", "1"}
                        or sorted(paths(body.decode())) != sorted(expected)):
                    raise RuntimeError(f"owner did not read exactly the sealed runs {expected}\n{body!r}")

            conn = http.client.HTTPConnection(address, timeout=60)
            try:
                conn.request(self.command, self.path, body=body, headers=dict(self.headers))
                response = conn.getresponse()
                data = response.read()
            finally:
                conn.close()

            if seal and response.status == 200 and data == b"ok":
                key, prefix = seal.group(1, 2, 3), int(seal[4])
                if key[1] == "0":
                    seen = before_seal.get(key, set())
                    suffix = len(seen) - prefix if native else 0
                    if suffix < 0 or seen != set(range(prefix)) | set(range(8192 - suffix, 8192)):
                        raise RuntimeError(f"unexpected pre-seal runs {seen}")
                    late[key] = 8191 - suffix if native else prefix
                seals[key] = prefix
                if len(seals) == 2:
                    sealed.set()
            if early or producer:
                if response.status != 200 or not data.endswith(b"\xff" * 4 + b"\0" * 4):
                    raise RuntimeError(f"expected a complete Arrow result, got {response.status} {data[:100]!r}")
            if producer:
                plan = json.loads(body[len(MARKER):])
                task = (plan["query"], str(plan["index"]), self.headers["Iceblood-Query-Id"])
                if not consumed.is_set() or task not in seals or task[1] != "0" or receipts:
                    raise RuntimeError(f"unexpected producer receipt {task}")
                receipts.append(task)

            self.send_response(response.status)
            for k, v in response.getheaders():
                if k.lower() not in ("content-length", "connection", "transfer-encoding"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if producer and cut:
                self.close_connection = True
                data = data[:-8]  # Lose the end marker after the owner has returned its result.
            self.wfile.write(data)
            if early:
                consumed.set()

        def handle(self):
            try:
                super().handle()
            except (ConnectionResetError, BrokenPipeError) as exc:
                if not cut or not receipts:
                    errors.append(exc)
            except Exception as exc:
                errors.append(exc)

        do_GET = do_POST = do_DELETE = forward

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gate) as proxy:
        proxy.daemon_threads = False
        thread = threading.Thread(target=proxy.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{proxy.server_port}"
        finally:
            proxy.shutdown()
            thread.join()
    if errors:
        raise errors[0]
    if not consumed.is_set() or len(receipts) != 1:
        raise RuntimeError("missing early owner result or late producer receipt")


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    _, queries = exchange_table(a, env, folder)
    sql = queries["group"]
    extra = ["--native-batches"] if a.native_batches else []
    roots = [folder / name for name in ("left", "right", "coordinator")]
    for root in roots:
        root.mkdir(mode=0o700)
    cmd = [a.binary, "--no-init", "--memory", "512", "--workers", "4", "--stats"]
    local = subprocess.run([*cmd, sql], env=env, capture_output=True, timeout=90, check=True)
    for cut in (False, True):
        with ExitStack() as stack:
            targets = addresses()
            urls = [stack.enter_context(gateway(targets[0], roots[0], cut, a.native_batches)), "http://" + targets[1]]
            for i, cpu in enumerate(sorted(os.sched_getaffinity(0))[:2]):
                stack.enter_context(worker(a.binary, host, cpu, targets[i], roots[i], urls, queries=2))
            result = subprocess.run([*cmd, "--distributed", ",".join(urls), "--exchange-dir", roots[2],
                                     "--worker-writes", "--stream-shuffle", "--distributed-chains", "--pipelined", *extra, sql],
                                    env=client, capture_output=True, timeout=90)
            log = result.stderr.decode(errors="replace")
            for root in roots:
                if any(root.iterdir()):
                    raise RuntimeError(f"exchange files left in {root}\n{log}")
        if cut:
            if not result.returncode or result.stdout or "distributed worker:" not in log or "exchange stream:" in log:
                raise RuntimeError(f"lost producer receipt did not abort before publication\n{log}")
            print("ok lost late receipt after early consumption, no output or leftover runs")
        else:
            if result.returncode or result.stdout != local.stdout or "exchange pipeline: group," not in log:
                raise RuntimeError(f"unexpected fallback, error or result\n{log}")
            if a.native_batches:
                match = re.search(r"exchange native: (\d+) batches, (\d+) live rows, 0 tail rows, (\d+) sent before end", log)
                if not match or int(match[2]) != a.rows * a.files or not 0 < int(match[3]) <= int(match[1]):
                    raise RuntimeError(f"expected live shuffle before the scan finished\n{log}")
                print("ok", match[0])
            print("ok owner returned a complete result from both sealed prefixes before a late block, exact local output")


def check_chains(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    table = fixture(a, env, folder)
    roots = [folder / name for name in ("left", "right", "coordinator")]
    for root in roots:
        root.mkdir(mode=0o700)
    cmd = [a.binary, "--no-init", "--memory", "1024", "--workers", "4", "--stats"]

    def expect(name, sql, chain=None, rows=(), enabled=True, fault=None):
        if not enabled or not chain or fault and fault != "quota":
            return  # Shared-storage proxy faults and chain selection have their own tests.
        flags = ["--distributed", ",".join(urls), "--exchange-dir", roots[2], "--worker-writes",
                 "--stream-shuffle", "--distributed-chains", "--pipelined"]
        if a.native_batches:
            flags.append("--native-batches")
        if fault:
            flags.extend(["--exchange-mb", "1"])
        result = subprocess.run([*cmd, *flags, sql], env=client, capture_output=True, timeout=90)
        log = result.stderr.decode(errors="replace")
        if any(any(root.iterdir()) for root in roots):
            raise RuntimeError(f"{name} left exchange files\\n{log}")
        if fault:
            if not result.returncode or result.stdout or "spill quota" not in log:
                raise RuntimeError(f"{name} expected a quota failure without output\\n{log}")
            print("ok", name, "aborted without output")
            return
        local = subprocess.run([*cmd, sql], env=env, capture_output=True, timeout=90, check=True)
        counts = [int(n) for n in re.findall(r"^exchange relay: \d+ tasks, (\d+) rows,", log, re.M)]
        if result.returncode or local.stdout != result.stdout or f"distributed chain: {chain}" not in log or counts != list(rows):
            raise RuntimeError(f"unexpected result or placement for {name}\\n{log}")
        kinds = re.findall(r"^exchange pipeline: (\w+),", log, re.M)
        if name in ("colocated ranks", "count join groups"):
            if kinds or "exchange barrier:" not in log:
                raise RuntimeError(f"expected a barrier for {name}\\n{log}")
        elif " -> ".join(kinds) != chain:
            raise RuntimeError(f"expected pipeline for {name}\\n{log}")
        print("ok", name, chain, "pipeline" if kinds else "barrier")

    with ExitStack() as stack:
        targets = addresses()
        urls = ["http://" + t for t in targets]
        for i, cpu in enumerate(sorted(os.sched_getaffinity(0))[:2]):
            stack.enter_context(worker(a.binary, host, cpu, targets[i], roots[i], urls, queries=2))
        cases(table, expect)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--native-batches", action="store_true")
    parser.set_defaults(files=4, rows=70000, workers=4)
    args = parser.parse_args()
    if args.native_batches:
        args.rows = 175000
    args.binary = args.binary.resolve(strict=True)
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp).resolve())
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check_chains(args, Path(tmp).resolve())
