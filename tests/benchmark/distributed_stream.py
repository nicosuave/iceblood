#!/usr/bin/env python3
"""Compare local execution, shared worker writes and direct worker shuffle.

    python3 tests/benchmark/distributed_stream.py ./previous ./iceblood --output stream.csv

Linux with procfs, taskset and prlimit. All three modes have the same two CPUs
and Iceberg snapshot. The coordinator shares a CPU with one worker, alternating
sides. Six rounds cover every order. Each CLI runs one warm-up and --repeat
warm executions. CSV counters are from the last execution, including self
transfers. A separate untimed group -> window run checks the sending processes
and the arrival of blocks before producer receipts. No proxy is used for timing.
"""
import argparse
from contextlib import ExitStack, contextmanager
import csv
import http.client
import http.server
import json
import os
from pathlib import Path
import re
import secrets
import socket
from statistics import median
import subprocess
import tempfile
import threading
import time

from distributed import engines, reap_engines, snapshot
import distributed_chains as chains
from distributed_constrained import exchange_table
from distributed_worker_tests import MARKER
import distributed_writes as writes


STATS = chains.STATS + ["stream_blocks", "stream_bytes"]


def addresses():
    # Reserve both ports together so both workers can start with the same peer list.
    with socket.socket() as left, socket.socket() as right:
        for sock in (left, right):
            sock.bind(("127.0.0.1", 0))
        return [f"127.0.0.1:{s.getsockname()[1]}" for s in (left, right)]


def pinned_engines(pid, cpu):
    pids = engines(pid)
    if pids == "unavailable":
        raise RuntimeError(f"no engine processes for server {pid}")
    children = sorted(int(p) for p in pids.split(","))
    if any(os.sched_getaffinity(p) != {cpu} for p in [pid, *children]):
        raise RuntimeError(f"expected server {pid} and engines {children} pinned to CPU {cpu}")
    return children


@contextmanager
def worker(binary, env, cpu, address, root, peers, *, queries=1, total_memory=None):
    cmd = [*writes.pinned([cpu]), binary, "serve", "--no-init", "--listen", address, "--allow-paths",
           "--queries", str(queries), "--trials", "0", "--workers", "1",
           *(["--memory", "512"] if total_memory is None else ["--total-memory", str(total_memory)]), "--cache-memory", "128",
           "--engine-memory", "1024", "--exchange-root", root]
    if peers:
        cmd.extend(["--shuffle-peers", ",".join(peers)])
    with tempfile.TemporaryFile() as log:
        proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=log)
        try:
            for _ in range(200):
                if proc.poll() is not None:
                    log.seek(0)
                    raise RuntimeError(log.read().decode(errors="replace"))
                conn = http.client.HTTPConnection(address, timeout=1)
                try:
                    conn.request("GET", "/v1/server", headers={"Authorization": "Bearer " + env["ICEBLOOD_TOKEN"]})
                    response = conn.getresponse()
                    response.read()
                    if response.status == 200:
                        break
                except OSError:
                    pass
                finally:
                    conn.close()
                time.sleep(0.05)
            else:
                raise RuntimeError(f"{address} did not start")
            engine = pinned_engines(proc.pid, cpu)[0]
            yield proc.pid, engine
            # The front can retain spare engines while previous results drain.
            children = pinned_engines(proc.pid, cpu)
            if engine not in children:
                raise RuntimeError(f"engine {engine} restarted")
            if len(children) > 1:
                print(f"server {proc.pid} pinned engines at shutdown: {children}")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def check_sender(pids, connection):
    """Match the client side of this loopback connection to a worker's open socket."""
    source = f"0100007F:{connection.getpeername()[1]:04X}"
    target = f"0100007F:{connection.getsockname()[1]:04X}"
    for line in Path("/proc/net/tcp").read_text().splitlines():
        fields = line.split()
        if fields[1:4] == [source, target, "01"]:
            for pid in pids:
                for fd in Path(f"/proc/{pid}/fd").iterdir():
                    try:
                        if os.readlink(fd) == f"socket:[{fields[9]}]":
                            return
                    except FileNotFoundError:
                        pass  # Another connection closed during the walk.
            break
    raise RuntimeError(f"block sender {source} is outside worker {pids}")


@contextmanager
def gateway(address, owner, root, workers=None, active=None, blocks=None, receipts=None, *, cut=None):
    """Observe a worker's query connections and incoming block POSTs."""
    class Gate(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True

        def forward(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            write = self.command == "POST" and self.path == "/v1/query" and body.startswith(MARKER)
            block = re.fullmatch(r"/v1/shuffle/([^/]+)/block/(\d+)/([^/]+)/(\d+)/(\d+)", self.path)
            # The transfer probe requires live sockets and files. Fault injection
            # may cancel a sibling and discard its files during this handler.
            if write and cut is None:
                plan = json.loads(body[len(MARKER):])
                task = (plan["query"], str(plan["index"]), self.headers["Iceblood-Query-Id"])
                active[task] = owner
            if block and cut is None:
                task = block.group(1, 2, 3)
                source = active[task]
                if (self.command != "POST" or int(block[4]) != owner
                        or not body.startswith(b"PAR1") or not body.endswith(b"PAR1")):
                    raise RuntimeError(f"invalid block at worker {owner}: {self.path}")
                check_sender([workers[source][1]], self.connection)

            conn = http.client.HTTPConnection(address, timeout=60)
            try:
                conn.request(self.command, self.path, body=body, headers=dict(self.headers))
                response = conn.getresponse()
                data = response.read()
            finally:
                conn.close()

            if write and cut is None:
                del active[task]
                receipts.append(len(data))
            if block and cut is None:
                if response.status != 200 or task not in active:
                    raise RuntimeError(f"late or rejected block at worker {owner}: {self.path}")
                attempt = root / f"iceblood-shuffle-{block[1]}" / f"p{block[2]}-{block[3]}"
                if (attempt / "runs" / f"{owner}-{block[5]}.parquet").read_bytes() != body:
                    raise RuntimeError(f"owner {owner} stored different data for {self.path}")
                blocks.append((task, source, owner, len(body)))
            self.send_response(response.status)
            for k, v in response.getheaders():
                if k.lower() not in ("content-length", "connection", "transfer-encoding"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if cut and response.status == 200 and cut(owner, self.path, body, self.headers):
                self.close_connection = True
                data = data[:-1]
            self.wfile.write(data)

        def handle(self):
            try:
                super().handle()
            except (ConnectionResetError, BrokenPipeError, ConnectionRefusedError):
                if not cut:
                    raise
                # A test may stop a worker or the coordinator may cancel sibling requests.

        do_GET = do_POST = do_DELETE = forward

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gate) as proxy:
        thread = threading.Thread(target=proxy.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{proxy.server_port}"
        finally:
            proxy.shutdown()
            thread.join()


def stats(mode, key, rows, counts, log):
    owners = 4 if mode == "pipelined" else 2
    if mode == "local" or key in counts:
        values = chains.stats("local" if mode == "local" else "chain", key, rows, counts.get(key), log, owners=owners)
    else:
        values = writes.stats("worker", key, rows * 4, log, owners=owners)
        values.extend([""] * (len(chains.STATS) - len(values)))
    stream = re.findall(r"^exchange stream: (.*)$", log, re.M)
    if mode not in ("stream", "pipelined"):
        if stream:
            raise RuntimeError(f"unexpected stream in {mode}\n{log}")
        return values + ["", ""]
    spill = values[chains.STATS.index("parquet_bytes")]
    match = re.fullmatch(rf"([1-9]\d*) blocks, {spill} bytes", stream[0]) if len(stream) == 1 else None
    if not match:
        raise RuntimeError(f"missing or inconsistent shuffle totals\n{log}")
    return values + [int(match[1]), spill]


def execute(binary, env, cpus, mode, urls, roots, key, sql, repeat):
    cmd = [*writes.pinned(cpus), binary, "--no-init", "--stats", "--repeat", str(repeat + 1),
           "--workers", "2", "--memory", str(512 * len(cpus)), "--cache-memory", str(128 * len(cpus))]
    if urls:
        root = roots["shared" if mode == "baseline" else "coordinator"]
        cmd.extend(["--distributed", ",".join(urls), "--exchange-dir", root, "--worker-writes", "--distributed-chains"])
    if mode in ("stream", "pipelined", "native", "incremental", "memory"):
        cmd.append("--stream-shuffle")
    if mode in ("pipelined", "native", "incremental", "memory"):
        cmd.append("--pipelined")
    if mode in ("native", "incremental", "memory"):
        cmd.append("--native-batches")
    if mode in ("incremental", "memory"):
        cmd.append("--incremental-receivers")
    if mode == "memory":
        cmd.extend(["--receiver-memory-mb", "64"])
    p = subprocess.run([*cmd, sql], capture_output=True, env=env, timeout=300)
    log = p.stderr.decode(errors="replace")
    times = [int(t) for t in re.findall(r"^time_us=(\d+)$", log, re.M)]
    if p.returncode or len(p.stdout.splitlines()) != 101 or len(times) != repeat + 1:
        raise RuntimeError(f"{key} {mode} failed\n{log}")
    for path in roots.values():
        if not path.is_dir() or any(path.iterdir()):
            raise RuntimeError(f"{key} {mode} did not clean up {path}\n{log}")
    return p.stdout, times, log


def run(a, env, cpus, mode, urls, roots, key, sql, counts, repeat):
    binary = a.baseline if mode == "baseline" else a.binary
    result, times, log = execute(binary, env, cpus, mode, urls, roots, key, sql, repeat)
    return result, times, stats(mode, key, a.rows, counts, log)


def probe(a, env, host, client, roots, sql, counts):
    key = "group_window"
    local, _, _ = run(a, env, a.cpus, "local", [], roots, key, sql, counts, 0)
    workers, active, blocks, receipts = [], {}, [], []
    with ExitStack() as stack:
        targets = addresses()
        urls = [stack.enter_context(gateway(addr, i, roots[i], workers, active, blocks, receipts))
                for i, addr in enumerate(targets)]
        for i, cpu in enumerate(a.cpus):
            workers.append(stack.enter_context(worker(a.binary, host, cpu, targets[i], roots[i], urls)))
        actual, _, counters = run(a, client, a.cpus[:1], "stream", urls, roots, key, sql, counts, 0)
    if actual != local or active or [len(blocks), sum(b[3] for b in blocks)] != counters[-2:]:
        raise RuntimeError("probe output, completion or shuffle accounting mismatch")
    totals = dict(zip(STATS, counters))
    ipc = totals["producer_ipc_bytes"] + totals["relay_ipc_bytes"]
    if len(receipts) != totals["worker_writes"] or sum(receipts) != ipc:
        raise RuntimeError("unexpected producer or relay response traffic through the coordinator")
    for src in (0, 1):
        for dst in (0, 1):
            # Both the scan and the relay on each CPU must reach each destination.
            if len({task for task, s, d, _ in blocks if (s, d) == (src, dst)}) != 2:
                raise RuntimeError(f"incomplete shuffle from worker {src} to {dst}")
    remote = [n for _, s, d, n in blocks if s != d]
    print(f"probe: {len(remote)} peer blocks ({sum(remote)} bytes) in both directions before producer receipts,"
          f" {len(blocks)} blocks ({counters[-1]} bytes) including self, worker sockets verified,"
          f" {sum(receipts)} receipt bytes to coordinator")


def measure(a, folder, writer):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    files, standalone = exchange_table(a, env, folder)
    table = snapshot(folder)
    counts = chains.cardinalities(a, env, table)
    queries = {key: standalone[key] for key in ("group", "join", "window")}
    queries.update(chains.queries(table))
    roots = {k: folder / f"exchange-{k}" for k in ("shared", "coordinator", 0, 1)}
    for root in roots.values():
        root.mkdir(mode=0o700)
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    probe(a, env, host, client, roots, queries["group_window"], counts)

    pools = {"local": ([], ["", ""])}
    with ExitStack() as stack:
        for mode, binary in (("baseline", a.baseline), ("stream", a.binary)):
            targets = addresses()
            urls = ["http://" + addr for addr in targets]
            pids = []
            for i, cpu in enumerate(a.cpus):
                root = roots[i] if mode == "stream" else roots["shared"]
                peers = urls if mode == "stream" else []
                pid, engine = stack.enter_context(worker(binary, host, cpu, targets[i], root, peers))
                print(f"{mode} CPU {cpu} server {pid} engine {engine} {urls[i]}")
                pids.append(pid)
            pools[mode] = urls, pids

        for key in a.queries or queries:
            samples = {mode: [] for mode in pools}
            answer = None
            for i in range(a.rounds):
                modes = list(pools)
                if i % 2:
                    modes.reverse()
                shift = (i // 2) % 3
                for order, mode in enumerate(modes[shift:] + modes[:shift], 1):
                    urls, pids = pools[mode]
                    cpus = [a.cpus[i % 2]] if urls else a.cpus
                    result, times, counters = run(a, client if urls else env, cpus, mode, urls, roots,
                                                  key, queries[key], counts, a.repeat)
                    if answer is None:  # The first round starts with local execution.
                        answer = result
                    elif result != answer:
                        raise RuntimeError(f"{key} {mode} round {i + 1}: CSV differs from local execution")
                    samples[mode].extend(times[1:])
                    writer.writerow([a.rows * files, files, key, i + 1, order, mode, "+".join(map(str, cpus)),
                                     *pids, *times, *counters])
            local, old, new = [median(s) / 1000 for s in samples.values()]
            print(f"{key} local {local:.3f} ms, baseline {old:.3f} ms, stream {new:.3f} ms,"
                  f" {old / new:.2f}x vs baseline, {local / new:.2f}x vs local")


def benchmark(description, previous, current, choices, columns, measure):
    parser = argparse.ArgumentParser(description=description, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("baseline", type=Path, help=previous)
    parser.add_argument("binary", type=Path, help=current)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cpus", type=int, nargs=2, default=sorted(os.sched_getaffinity(0))[:2])
    parser.add_argument("--sizes", type=int, nargs="+", default=[70000, 350000], help="rows per file")
    parser.add_argument("--queries", nargs="+", choices=choices)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--repeat", type=int, default=3)
    parser.set_defaults(files=4, workers=4)
    a = parser.parse_args()
    if len(set(a.cpus)) != 2 or not set(a.cpus) <= os.sched_getaffinity(0):
        parser.error("need two distinct CPUs in the current affinity mask")
    if min(a.sizes) < 1024 or min(a.repeat, a.rounds) < 1:
        parser.error("need at least 1024 rows per file and positive repeat and round counts")
    a.baseline = a.baseline.resolve(strict=True)
    a.binary = a.binary.resolve(strict=True)
    for binary in (a.baseline, a.binary):
        print(binary, subprocess.check_output([binary, "--version"], text=True).strip())
    with reap_engines(), a.output.open("x", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["rows", "files", "query", "round", "order", "mode", "cli_cpus", "server_a", "server_b",
                         "first_us", *[f"warm_{i+1}_us" for i in range(a.repeat)], *columns])
        for a.rows in a.sizes:
            with tempfile.TemporaryDirectory() as folder:
                measure(a, Path(folder).resolve(), writer)
                out.flush()


if __name__ == "__main__":
    benchmark(__doc__, "previous release with --distributed-chains", "new release with --stream-shuffle",
              ["group", "join", "window", *chains.queries("t")], STATS, measure)
