"""Check remote row positions and local payload reads on wide Iceberg scans."""
import argparse
import csv
import heapq
import io
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from distributed import engines, invoke, reap_engines, server, snapshot


def wide(binary, env, folder, shadow=False):
    folder.mkdir()
    columns = ", ".join(f"x{j} BIGINT" for j in range(33))
    values = ", ".join(f"i+{j}" for j in range(33))
    extra = ", File_Row_Number BIGINT" if shadow else ""
    create = f"CREATE TABLE t(id BIGINT, score BIGINT, label VARCHAR, {columns}{extra})"
    # Keep the one-file Top-N case splittable across real row groups.
    invoke(binary, env, create + """ WITH ('write.parquet.row-group-size-bytes'='262144',
           'write.parquet.compression-codec'='none', 'iceblood.parquet.delta-encodings'='false')""", 1, folder=folder)
    low = 0
    for n in [150_013, 80_001, 35_002, 60_005, 45_007]:
        sql = f"""INSERT INTO t SELECT i, (i*1009)%100003, 'r-'||i, {values}{', -1' if shadow else ''}
            FROM range({low}, {low + n}) r(i)"""
        invoke(binary, env, sql, 1, folder=folder)
        low += n
        yield snapshot(folder), low


def check(a, root):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    secret = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=secret)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=secret)
    work = root / "exchange"
    work.mkdir()
    catalog = root / "wide"
    tables = list(wide(a.binary, env, catalog))
    previous, n = tables[-1]
    first, m = tables[0]
    shadows = wide(a.binary, env, root / "shadow", True)
    next(shadows)
    shadow, seen = next(shadows)
    dropped = {0, 100003, 200006, 300009, 135}
    invoke(a.binary, env, f"DELETE FROM t WHERE id IN ({','.join(map(str,sorted(dropped)))})", 1, folder=catalog)
    now = snapshot(catalog)
    with server(a, host) as (l, p), server(a, host) as (r, q):
        print("engine PIDs", engines(p), engines(q))

        def run(name, sql, kind, files=None, shared=True):
            args = [a.binary, "--no-init", "--workers", str(a.workers), "--stats", "--memory", "512"]
            local = subprocess.run([*args, sql], env=env, capture_output=True, text=True, timeout=90, check=True)
            flags = ["--distributed", f"{l},{r}"]
            if shared:
                flags.extend(["--exchange-dir", work])
            remote = subprocess.run([*args, *flags, sql], env=client, capture_output=True, text=True, timeout=90)
            if remote.returncode or remote.stdout != local.stdout or any(work.iterdir()):
                raise RuntimeError(f"{name} mismatch\n{remote.stderr}")
            parts = re.findall(r"^distributed gather: (.*)$", remote.stderr, re.M)
            print(name, parts, flush=True)
            if kind and not any(part.endswith(f"({kind})") for part in parts):
                raise RuntimeError(f"{name} missing {kind}\n{remote.stderr}")
            if not kind and (parts or "distributed exchange:" in remote.stderr):
                raise RuntimeError(f"{name} expected local\n{remote.stderr}")
            if files and (len(parts) != 1 or not parts[0].startswith(f"2 tasks, {files} files, 60 partial rows, ")
                          or not re.search(r"^scan .*: 23 rows read, 23 kept,", remote.stderr, re.M)):
                raise RuntimeError(f"{name} position or payload reads\n{remote.stderr}")
            return list(csv.reader(io.StringIO(remote.stdout)))[1:]

        for name, path, size, files, removed, shared in [
            ("single", first, m, 1, set(), True), ("several", previous, n, 5, set(), True),
            ("deleted", now, n, 5, dropped, True), ("gather", previous, n, 5, set(), False),
            ("shadow", shadow, seen, None, set(), True),
        ]:
            sql = f"SELECT * FROM {path} ORDER BY score, id LIMIT 23 OFFSET 7"
            rows = run(name, sql, "top" if files else None, files, shared)
            ranked = heapq.nsmallest(30, ((i*1009 % 100003, i) for i in range(size) if i not in removed))
            expected = [[str(i), str(score), f"r-{i}", *[str(i+j) for j in range(33)]] for score, i in ranked[7:]]
            if not files:
                expected = [row + ["-1"] for row in expected]
            if rows != expected:
                raise RuntimeError(f"{name} independent result mismatch")
        sql = f"""WITH bins AS (SELECT i AS k FROM range(4) t(i))
            SELECT k, count(*) FROM {previous} f JOIN bins ON f.id >= k*100000 AND f.id < (k+1)*100000
            GROUP BY k ORDER BY k"""
        rows = run("range", sql, "scan")
        if rows != [[str(i), str(min(n-i*100000, 100000))] for i in range(4)]:
            raise RuntimeError("range bucket counts")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=lambda s: str(Path(s).resolve(strict=True)))
    parser.add_argument("--workers", type=int, default=4)
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        check(parser.parse_args(), Path(folder))
