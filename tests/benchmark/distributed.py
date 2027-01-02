#!/usr/bin/env python3
"""Compare one query process with two local servers reading the same Iceberg snapshot.

    python3 tests/benchmark/distributed.py ./iceblood --files 8 --rows 1000000 --workers 4 --repeat 7

Rows are per insert. One CLI invocation per measurement runs a warm-up followed by
--repeat timed iterations. The engine median excludes warm-up. Wall time covers
the entire CLI invocation including its startup, warm-up and CSV output. The
two servers are already running. Threads are matched for scans only. Both
servers and the additional coordinator share this machine and its page cache.
"""
import argparse
from contextlib import contextmanager
import http.client
import os
from pathlib import Path
import re
import secrets
import socket
from statistics import median
import subprocess
import sys
import tempfile
import time


def invoke(binary, env, sql, workers, endpoints=(), repeat=1, folder=None, loss=False):
    cmd = [binary, "--no-init", "--workers", str(workers), "--memory", "1024", "--cache-memory", "256"]
    if folder:
        cmd.extend(["--folder", str(folder)])
    else:
        cmd.extend(["--stats", "--repeat", str(repeat)])
    if endpoints:
        cmd.extend(["--distributed", ",".join(endpoints)])
    start = time.perf_counter()
    run = subprocess.run([*cmd, sql], capture_output=True, text=True, env=env, timeout=300)
    wall_ms = (time.perf_counter() - start) * 1000
    if loss:
        if not run.returncode or run.stdout.strip() or "distributed" not in run.stderr.lower():
            raise RuntimeError(f"expected worker failure without partial output: {run}")
    elif run.returncode:
        raise RuntimeError(f"{sql}\n{run.stderr}")
    return run, wall_ms


def make_table(a, env, folder):
    # z takes only even values. k=0 has no non-null x. k=2 sums beyond 64 bits.
    # Exactly one row with x=-500001 passes the filter, for the delete test.
    ddl = ["CREATE TABLE t (k BIGINT, x BIGINT, z BIGINT)"]
    for f in range(a.files):
        ddl.append(f"""INSERT INTO t SELECT
            CASE WHEN i % 32 <> 1 THEN i % 32 END,
            CASE WHEN i = 1 THEN -500001
                 WHEN i % 32 = 2 THEN 9223372036854775807 - i
                 WHEN i % 32 <> 0 AND i % 11 <> 0 THEN (hash(i) % 1000003)::BIGINT - 500000 END,
            CASE WHEN i = 1 THEN 1026 ELSE (hash(i) % 1009) * 2 END
            FROM range({f * a.rows}, {(f + 1) * a.rows}) r(i)""")
    invoke(a.binary, env, ";".join(ddl), a.workers, folder=folder)
    data = list((folder / "t" / "data").glob("*.parquet"))
    if len(data) < 2:
        raise RuntimeError("expected at least two Parquet files")
    print(f"{a.files * a.rows:,} rows, {len(data)} files, {sum(p.stat().st_size for p in data):,} bytes")
    return snapshot(folder), len(data)


def snapshot(folder):
    metadata = folder / "t" / "metadata"
    version = (metadata / "version-hint.text").read_text().strip()
    path = (metadata / f"v{version}.metadata.json").resolve(strict=True)
    return "'" + path.as_posix().replace("'", "''") + "'"


@contextmanager
def reap_engines():
    """Collect the servers' engine children even in Linux containers without an init process."""
    if sys.platform != "linux":
        yield
        return
    import ctypes
    prctl = ctypes.CDLL(None).prctl
    if prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
        yield
        return
    try:
        yield
    finally:
        # The scripts have already waited for every direct child at this point.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                if os.waitpid(-1, os.WNOHANG)[0] == 0:
                    time.sleep(0.02)
            except ChildProcessError:
                break
        prctl(36, 0, 0, 0, 0)


@contextmanager
def server(a, env, prefix=(), extra=()):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    address = f"127.0.0.1:{port}"
    cmd = [*prefix, a.binary, "serve", "--no-init", "--listen", address, "--allow-paths", "--queries", "1",
           "--trials", "0", "--workers", str(a.workers // 2), "--memory", "512", "--cache-memory", "128", *extra]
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
                    result = conn.getresponse()
                    result.read()
                    if result.status == 200:
                        break
                except OSError:
                    pass
                finally:
                    conn.close()
                time.sleep(0.05)
            else:
                raise RuntimeError(f"{address} did not start")
            yield "http://" + address, proc.pid
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def engines(parent):
    """Show the actual subprocesses doing the scans, where procfs is available."""
    pids = []
    if sys.platform == "linux":
        for status in Path("/proc").glob("[0-9]*/status"):
            try:
                if f"PPid:\t{parent}\n".encode() in status.read_bytes() and b"--as-engine\0" in status.with_name("cmdline").read_bytes():
                    pids.append(status.parent.name)
            except OSError:
                pass
    return ",".join(pids) or "unavailable"


def compare(a, env, endpoints, name, sql, distributed=True, timed_files=None):
    repeat = a.repeat + 1 if timed_files else 1
    results = []
    for pool in ((endpoints, ()) if timed_files and a.gather_first else ((), endpoints)):
        run, wall = invoke(a.binary, env, sql, a.workers, pool, repeat)
        gathers = re.findall(r"^distributed gather: (.*)$", run.stderr, re.M)
        expected_tasks = 2 if pool and distributed else 0
        actual_tasks = [int(line.split()[0]) for line in gathers]
        if actual_tasks != ([expected_tasks] if expected_tasks else []):
            raise RuntimeError(f"unexpected placement for {name}: {sql}\n{run.stderr}")
        times = [int(t) / 1000 for t in re.findall(r"^time_us=(\d+)$", run.stderr, re.M)]
        if len(times) != repeat:
            raise RuntimeError(f"expected {repeat} times\n{run.stderr}")
        if timed_files and pool:
            remote_gathers = gathers
            if not gathers[0].startswith(f"2 tasks, {timed_files} files, "):
                raise RuntimeError(f"incomplete file assignment: {gathers[0]}")
        results.append((run.stdout, median(times[1:] or times), wall, times))
    if timed_files and a.gather_first:
        results.reverse()

    (expected, local, lwall, ltimes), (actual, remote, rwall, rtimes) = results
    if not expected.strip() or expected != actual:
        raise RuntimeError(f"{name}: results differ\nlocal: {expected}\nwith workers: {actual}")
    if timed_files:
        print(f"{name:16} {local:10.3f} {remote:10.3f} {local / remote:9.2f}x {lwall:10.3f} {rwall:10.3f}")
        print(f"  first execution {ltimes[0]:.3f} / {rtimes[0]:.3f} ms, {remote_gathers[0]}")
        print(f"  warm samples in ms, local {ltimes[1:]} / gather {rtimes[1:]}")
    else:
        print(f"ok {name} ({'two tasks' if distributed else 'local fallback'})")
    return actual


def benchmark(a, folder):
    token = secrets.token_hex(24)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    table, files = make_table(a, env, folder)
    source = f"FROM {table} WHERE z >= 512 AND z <= 1756"
    scalar = f"SELECT count(*) {source}"
    grouped = f"SELECT k, count(*), count(x), min(x), max(x), sum(x) {source} GROUP BY k ORDER BY k"
    with server(a, host) as (left, pid1):
        with server(a, host) as (right, pid2):
            endpoints = (left, right)
            print(f"{a.workers} local scan threads vs 2 x {a.workers // 2}, {a.repeat} timed iterations after warm-up")
            print("gather first" if a.gather_first else "local first")
            print("                      local     gather    speedup  wallLocal wallGather (ms)")
            compare(a, client, endpoints, "filtered count", scalar, timed_files=files)
            groups = compare(a, client, endpoints, "grouped", grouped, timed_files=files)
            rows = dict(row.split(",", 1) for row in groups.splitlines()[1:])
            if "NULL" not in rows or not rows["0"].endswith(",0,NULL,NULL,NULL") or int(rows["2"].split(",")[-1]) < 2**63:
                raise RuntimeError("fixture must exercise a NULL key, all-NULL group and a sum wider than 64 bits")
            print(f"servers {left} pid={pid1} engine={engines(pid1)}, {right} pid={pid2} engine={engines(pid2)}")
            empty = compare(a, client, endpoints, "empty filter", f"SELECT count(*), min(x), max(x) FROM {table} WHERE z = 513")
            if empty.splitlines()[-1] != "0,NULL,NULL":
                raise RuntimeError("empty scalar aggregate should return zero and two NULLs")
            compare(a, client, endpoints, "distinct", f"SELECT count(DISTINCT k) {source}")
            compare(a, client, endpoints, "metadata only", f"SELECT count(*) FROM {table}", distributed=False)

            # A position delete in the newest snapshot must not change the pinned one.
            deleted, _ = invoke(a.binary, env, "DELETE FROM t WHERE x = -500001; SELECT count(*) FROM t.delete_files",
                                a.workers, folder=folder)
            if int(deleted.stdout.splitlines()[-1]) < 1:
                raise RuntimeError("fixture did not produce a delete file")
            before = compare(a, client, endpoints, "pinned snapshot", scalar)
            after = compare(a, client, endpoints, "position deletes", scalar.replace(table, snapshot(folder)))
            if int(before.splitlines()[-1]) != int(after.splitlines()[-1]) + 1:
                raise RuntimeError("delete did not affect the selected rows")

        # A successful query must depend on both addresses, in either order.
        for pool in (endpoints, endpoints[::-1]):
            invoke(a.binary, client, scalar, a.workers, pool, loss=True)
        print("ok unavailable worker in either position fails without partial output")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--files", type=int, default=8, help="number of inserts")
    parser.add_argument("--rows", type=int, default=100000, help="rows per insert")
    parser.add_argument("--workers", type=int, default=4, help="total scan threads, split evenly")
    parser.add_argument("--gather-first", action="store_true", help="time the two servers first")
    parser.add_argument("--repeat", type=int, default=5)
    a = parser.parse_args()
    a.binary = a.binary.resolve(strict=True)
    if a.workers < 2 or a.workers % 2 or a.files < 2 or a.rows < 1024 or a.repeat < 1:
        parser.error("need even workers >= 2, files >= 2, rows >= 1024, repeat >= 1")
    print(subprocess.check_output([a.binary, "--version"], text=True).strip())
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        benchmark(a, Path(folder).resolve())


if __name__ == "__main__":
    main()
