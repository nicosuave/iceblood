"""Verify a result larger than the gather limit against an ordered local CSV on Linux.

    python3 tests/benchmark/distributed_exchange_large.py ./iceblood
"""
import argparse
import filecmp
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import time

from distributed import engines, invoke, reap_engines, server, snapshot


def footprint(pid):
    try:
        status = Path(f"/proc/{pid}/status").read_text()
    except (FileNotFoundError, ProcessLookupError):
        return 0
    high = re.search(r"^VmHWM:\s*(\d+)", status, re.M)
    return int(high[1]) if high else 0


def measure(cmd, client, out, root, local):
    rss, shared_files, local_files = 0, 0, 0
    with out.open("wb") as f, tempfile.TemporaryFile() as log:
        with subprocess.Popen(cmd, stdout=f, stderr=log, env=client) as proc:
            deadline = time.monotonic() + 240
            while proc.poll() is None:
                if time.monotonic() > deadline:
                    proc.kill()
                    raise TimeoutError("large exchange timed out")
                rss = max(rss, footprint(proc.pid))
                shared_files = max(shared_files, sum(1 for _ in root.glob("*/*/*.parquet")))
                local_files = max(local_files, sum(1 for _ in local.glob("*/*")))
                time.sleep(0.02)
            log.seek(0)
            stderr = log.read().decode()
            if proc.returncode:
                raise RuntimeError(stderr[:1500])
            print(out.name, "sampled peak RSS KiB", rss, "shared files", shared_files, "local files", local_files)
            for line in stderr.splitlines():
                if line.startswith(("time_us=", "distributed exchange:", "exchange IPC:")):
                    print(line)
            if any(root.iterdir()) or any(local.iterdir()):
                raise RuntimeError("leaked files")
            return stderr


def check(a, folder):
    token = secrets.token_hex(24)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    host = dict(env, ICEBLOOD_TOKEN=token)
    root, local = folder / "shared", folder / "private"
    root.mkdir()
    local.mkdir()
    keys = 1_200_000
    ddl = ["CREATE TABLE t(k BIGINT, x BIGINT)"]
    for i in range(4):
        ddl.append(f"INSERT INTO t SELECT i, (hash(i) % 1000003)::BIGINT + {i} FROM range({keys}) t(i)")
    invoke(a.binary, env, ";".join(ddl), a.workers, folder=folder)
    table = snapshot(folder)
    sql = f"SELECT k,count(*),sum(x),avg(x),min(x),max(x) FROM {table} GROUP BY k ORDER BY k"
    print("keys", keys, "input", 4 * keys)
    with server(a, host) as (u, p), server(a, host) as (v, q):
        cmd = [a.binary, "--no-init", "--workers", str(a.workers), "--stats", "--temp", local]
        control, out = folder / "control.csv", folder / "exchange.csv"
        measure([*cmd, "--memory", "1024", "--cache-memory", "256", sql], env, control, root, local)
        remote = [*cmd, "--memory", "128", "--cache-memory", "32", "--distributed", f"{u},{v}",
                  "--exchange-dir", root, sql]
        stderr = measure(remote, dict(env, ICEBLOOD_WORKER_TOKEN=token), out, root, local)
        ipc = re.search(r"exchange IPC: (\d+) producer bytes, (\d+) owner bytes", stderr)
        if not ipc or int(ipc[2]) <= 64 * 1024 * 1024 or f"{keys} result rows (group)" not in stderr:
            raise RuntimeError("expected >64 MiB of owner IPC")
        if not filecmp.cmp(control, out, shallow=False):
            raise RuntimeError("mismatched CSV")
        with out.open("rb") as f:
            if sum(1 for _ in f) != keys + 1:
                raise RuntimeError("wrong answer size")
        print("ok byte-identical", out.stat().st_size, "CSV bytes, engine PIDs", engines(p), engines(q))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as d:
        check(args, Path(d).resolve())
