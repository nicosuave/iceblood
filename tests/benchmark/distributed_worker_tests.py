#!/usr/bin/env python3
"""Check worker partition publication, lost receipts, quotas and cleanup.

    python3 tests/benchmark/distributed_worker_tests.py ./iceblood
"""
import argparse
from contextlib import contextmanager
import http.client
import http.server
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading

from distributed import invoke, reap_engines, server, snapshot
from distributed_constrained import exchange_table
from distributed_exchange import paths


MARKER = b"ICEBLOOD_EXCHANGE_V1 "


@contextmanager
def gateway(address, root, cuts=0):
    """Inspect each completed attempt before the coordinator sees the response headers."""
    class Gate(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def forward(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            query = self.command == "POST" and self.path == "/v1/query"
            producer = query and body.startswith(MARKER)
            if producer:
                request = json.loads(body[len(MARKER):])
                qid = self.headers["Iceblood-Query-Id"]
                query_dir = root / f"iceblood-exchange-{request['query']}"
                attempt = query_dir / f"p{request['index']}-{qid}"
                directory = attempt / "runs"
                if not qid or qid in proxy.attempts or directory.exists():
                    raise RuntimeError(f"expected a fresh producer attempt: {qid}")
                if any(p.exists() for p in proxy.attempts.values()):
                    raise RuntimeError("retry started before discarding the failed attempt")
                proxy.attempts[qid] = attempt
            elif query:
                proxy.owners.append(paths(body.decode()))

            conn = http.client.HTTPConnection(address.removeprefix("http://"), timeout=30)
            try:
                conn.request(self.command, self.path, body=body, headers=dict(self.headers))
                response = conn.getresponse()
                data = response.read()
            finally:
                conn.close()

            cut = False
            if producer and response.status == 200:
                runs = {}
                for path in directory.glob("*.parquet"):
                    with path.open("rb") as f:
                        header = f.read(4)
                        f.seek(-4, os.SEEK_END)
                        if header != b"PAR1" or f.read() != b"PAR1":
                            raise RuntimeError(f"incomplete Parquet run {path}")
                        runs[path] = f.tell()
                proxy.completed.append((runs, len(data)))
                cut = len(proxy.completed) <= cuts
            elif query and response.status == 200:
                proxy.owner_bytes += len(data)
            self.send_response(response.status)
            for k, v in response.getheaders():
                if k.lower() not in ("content-length", "connection", "transfer-encoding"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if cut:
                self.close_connection = True
                data = data[:-8]  # Lose the end marker after the worker has finished writing.
            self.wfile.write(data)

        def handle(self):
            try:
                super().handle()
            except (ConnectionResetError, BrokenPipeError):
                pass  # The coordinator cancels the peer on terminal failure.
            except Exception as exc:
                proxy.errors.append(exc)

        do_GET = do_POST = do_DELETE = forward

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gate) as proxy:
        proxy.daemon_threads = False
        proxy.attempts, proxy.completed, proxy.owners, proxy.errors = {}, [], [], []
        proxy.owner_bytes = 0
        proxy.url = f"http://127.0.0.1:{proxy.server_port}"
        thread = threading.Thread(target=proxy.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield proxy
        finally:
            proxy.shutdown()
            thread.join()
    if proxy.errors:
        raise proxy.errors[0]


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    _, queries = exchange_table(a, env, folder)
    sql = queries["group"]
    # Random numbers take more than the 1 MiB that the quota case allows.
    numbers = folder / "numbers"
    numbers.mkdir()
    invoke(a.binary, env, "CREATE TABLE t (k BIGINT, x BIGINT);" + ";".join(
        f"INSERT INTO t SELECT i, (hash(i) % 1000000007)::BIGINT FROM range({i * 100_000}, {(i + 1) * 100_000}) r(i)" for i in range(4)), a.workers, folder=numbers)
    wide = f"SELECT k, x FROM {snapshot(numbers)} ORDER BY x, k"
    local, _ = invoke(a.binary, env, sql, a.workers)
    root = folder / "worker's exchange"
    root.mkdir(mode=0o700)
    missing = subprocess.run([a.binary, "--no-init", "--worker-writes", "SELECT 1"], env=env, capture_output=True,
                             text=True, timeout=10)
    if not missing.returncode or "--worker-writes requires --exchange-dir" not in missing.stderr:
        raise RuntimeError(f"expected --exchange-dir requirement\n{missing.stderr}")
    print("ok --worker-writes requires --exchange-dir")
    extra = ["--exchange-root", root]
    denied = subprocess.run([a.binary, "serve", "--no-init", *extra], env=host, capture_output=True,
                            text=True, timeout=10)
    if not denied.returncode or "--exchange-root requires --allow-paths" not in denied.stderr:
        raise RuntimeError(f"expected --allow-paths requirement\n{denied.stderr}")
    print("ok --exchange-root requires --allow-paths")

    link = folder / "link"
    link.symlink_to(root)
    for bad in ["/", "relative", f"{root}/.", f"{root}/..", f"{root}/*", folder / "missing", link]:
        denied = subprocess.run([a.binary, "serve", "--no-init", "--allow-paths", "--exchange-root", bad],
                                env=host, capture_output=True, text=True, timeout=10)
        if not denied.returncode or "--exchange-root needs a trusted absolute directory" not in denied.stderr:
            raise RuntimeError(f"expected rejection of {bad}\n{denied.stderr}")
    print("ok root validation")

    def expect(name, left, right, cuts=0, quota=False, error=None):
        with gateway(left, root, cuts) as x, gateway(right, root) as y:
            cmd = [a.binary, "--no-init", "--workers", str(a.workers), "--stats", "--memory", "1024",
                   "--cache-memory", "256", "--distributed", f"{x.url},{y.url}", "--exchange-dir", root,
                   "--worker-writes"]
            if quota:
                cmd.extend(["--exchange-mb", "1"])
            run = subprocess.run([*cmd, wide if quota else sql], env=client, capture_output=True, text=True, timeout=90)
        if not root.is_dir() or any(root.iterdir()):
            raise RuntimeError(f"{name} did not clean up the exchange directory")
        if not x.attempts and not y.attempts:
            raise RuntimeError(f"{name} never dispatched a worker write\n{run.stderr}")
        if cuts and (len(x.completed) != 2 or len(x.attempts) != 2 or not all(runs for runs, _ in x.completed)):
            raise RuntimeError(f"{name} expected two completed writes with distinct IDs\n{run.stderr}")
        if error:
            if not run.returncode or run.stdout or error not in run.stderr or x.owners or y.owners:
                raise RuntimeError(f"{name} expected failure before owner dispatch\n{run.stderr}")
            if not cuts and (len(x.attempts) > 1 or len(y.attempts) > 1):
                raise RuntimeError(f"{name} retried a terminal error")
            print("ok", name, "without owner queries or partial output")
            return

        if run.returncode or not run.stdout or run.stdout != local.stdout:
            raise RuntimeError(f"{name} differs from local execution\n{run.stderr}")
        committed = {}
        sent = received = 0
        for i, proxy in enumerate((x, y)):
            expected = 1 + (cuts if i == 0 else 0)
            if len(proxy.completed) != expected or len(proxy.attempts) != expected or len(proxy.owners) != 1:
                raise RuntimeError(f"{name} unexpected attempts or owners\n{run.stderr}")
            runs, size = proxy.completed[-1]
            if {p.name.split("-")[0] for p in runs} != {"0", "1"}:
                raise RuntimeError(f"{name} missing worker partitions before receipt: {runs}")
            committed.update(runs)
            sent += size
            received += proxy.owner_bytes
        for owner, proxy in enumerate((x, y)):
            expected = sorted(p for p in committed if p.name.startswith(f"{owner}-"))
            if sorted(proxy.owners[0]) != expected:
                raise RuntimeError(f"{name} owner {owner} must read exactly the winning runs")
        spill = sum(committed.values())
        expected = [
            f"distributed exchange: 2 producers, 2 owners, 280000 input rows, {spill} spill bytes, 200 result rows (group)",
            f"exchange worker writes: 2 attempts, {spill} bytes",
            f"exchange IPC: {sent} producer bytes, {received} owner bytes, {cuts} retries",
        ]
        if any(run.stderr.splitlines().count(line) != 1 for line in expected) or not 0 < sent < spill:
            raise RuntimeError(f"{name} expected {expected}\n{run.stderr}")
        print("ok", name, expected[-1])

    with server(a, host, extra=extra) as (left, _), server(a, host, extra=extra) as (right, _):
        expect("partitions before receipts", left, right)
        expect("lost receipt", left, right, cuts=1)
        expect("both receipts lost", left, right, cuts=2, error="distributed worker")
        expect("worker spill quota", left, right, quota=True, error="spill quota")
    other = folder / "different-root"
    other.mkdir(mode=0o700)
    mismatch = ["--exchange-root", other]
    with server(a, host, extra=mismatch) as (left, _), server(a, host, extra=mismatch) as (right, _):
        expect("wrong shared root", left, right, error="cannot claim distributed exchange attempt")
        if any(other.iterdir()):
            raise RuntimeError("worker created a missing coordinator directory")
    trials = [*extra, "--trials", "1"]
    with server(a, host, extra=trials) as (left, _), server(a, host, extra=trials) as (right, _):
        expect("trial-enabled servers", left, right)
    with server(a, host) as (left, _), server(a, host) as (right, _):
        expect("worker writes disabled", left, right, error="requires --exchange-root")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.set_defaults(workers=4, files=4, rows=70000)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    with reap_engines(), tempfile.TemporaryDirectory() as directory:
        check(args, Path(directory).resolve())
