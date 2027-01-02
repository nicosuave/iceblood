#!/usr/bin/env python3
"""Measure physical read overlap as more engines share a single Parquet file.

    python3 tests/benchmark/distributed_ranges.py ./iceblood --servers 2 4 8 --output ranges.csv

The coordinator reports rows sent by each stage. Replay captured producer statements
to measure their Parquet reads. This measures read volume, not latency.
"""
import argparse
from contextlib import ExitStack
import csv
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

from distributed import engines, invoke, reap_engines, server, snapshot
from distributed_exchange import gateway


ROWS = 524288
KEYS = 4096


def reads(binary, env, sql):
    run = subprocess.run([binary, "--no-init", "--workers", "1", "--stats", "--mode", "trash", sql],
                         env=env, text=True, capture_output=True, timeout=60)
    m = re.search(r"groups: (\d+), groups_pruned: (\d+).*?rows_in: (\d+).*?bytes_read: (\d+)", run.stderr)
    if run.returncode or not m:
        raise RuntimeError(run.stderr)
    groups, skipped, rows, size = map(int, m.groups())
    return groups, groups - skipped, rows, size


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    root = folder / "exchange"
    root.mkdir()
    invoke(a.binary, env, f"""CREATE TABLE t(id BIGINT, k BIGINT) WITH
        ('write.parquet.row-group-size-bytes'='262144', 'write.parquet.compression-codec'='none',
         'iceblood.parquet.delta-encodings'='false');
        INSERT INTO t SELECT i, i%{KEYS} FROM range({ROWS}) r(i)""", 1, folder=folder)
    table = snapshot(folder)
    if len(list((folder / "t" / "data").glob("*.parquet"))) != 1:
        raise RuntimeError("expected one file")
    sql = f"SELECT k,count(*),min(id),max(id),sum(id) FROM {table} GROUP BY k ORDER BY k"
    local, _ = invoke(a.binary, env, sql, 2)
    n = ROWS // KEYS
    expected = [f"{k},{n},{k},{k+ROWS-KEYS},{n*k+KEYS*n*(n-1)//2}" for k in range(KEYS)]
    if local.stdout.splitlines()[1:] != expected:
        raise RuntimeError("single-node result does not match the generated rows")
    groups, read, rows, size = reads(a.binary, env, f"SELECT id,k FROM {table}")
    if rows != ROWS or not size or groups < 3 or groups != read:
        raise RuntimeError(f"unexpected full scan {groups} groups, {read} read, {rows} rows, {size} bytes")
    report = [(1, groups, read, rows, size, 0, 0)]
    print(f"one file, {groups} groups, {rows} rows, {size} column bytes")
    with ExitStack() as stack:
        hosts = []
        for count in sorted(set(a.servers)):
            while len(hosts) < count:
                hosts.append(stack.enter_context(server(a, dict(env, ICEBLOOD_TOKEN=token))))
            with ExitStack() as ports:
                gates = [ports.enter_context(gateway(url, root)) for url, _ in hosts]
                urls = ",".join(g.url for g in gates)
                cmd = [a.binary, "--no-init", "--workers", "4", "--memory", "1024", "--stats",
                       "--distributed", urls, "--exchange-dir", root, sql]
                run = subprocess.run(cmd, env=dict(env, ICEBLOOD_WORKER_TOKEN=token), capture_output=True,
                                     text=True, timeout=180)
                producers = min(count, groups)
                stage = (rf"^distributed exchange: {producers} producers, {count} owners, {ROWS} input rows, "
                         rf"\d+ spill bytes, {KEYS} result rows \(group\)$")
                if run.returncode or run.stdout != local.stdout or not re.search(stage, run.stderr, re.M) or any(root.iterdir()):
                    raise RuntimeError(run.stderr)
                if any(len(g.scans) > 1 or len(g.owner_sql) != 1 for g in gates):
                    raise RuntimeError("expected at most one scan and exactly one partition per server")
                statements = [g.scans[0][1] for g in gates if g.scans]
                if len(statements) != producers:
                    raise RuntimeError(f"expected {producers} disjoint producer ranges")
            bounds = []
            total = physical = column_bytes = 0
            for statement in statements:
                interval = re.search(r"t\.file_row_number >= (\d+) AND t\.file_row_number < (\d+)", statement)
                if not interval:
                    raise RuntimeError(statement)
                lo, hi = map(int, interval.groups())
                bounds.append((lo, hi))
                all_groups, used, nrows, nbytes = reads(a.binary, env, statement)
                if all_groups != groups or not 0 < used < groups or nrows != hi - lo:
                    raise RuntimeError(f"unexpected physical reads for {lo}..{hi}")
                total += used
                physical += nrows
                column_bytes += nbytes
            end = 0
            for lo, hi in sorted(bounds):
                if lo != end or hi <= lo:
                    raise RuntimeError(f"overlap or gap in {bounds}")
                end = hi
            # Complete footer counts let every boundary coincide with a row group.
            if end != ROWS or total != groups or physical != ROWS or column_bytes != size:
                raise RuntimeError(f"invalid file coverage {bounds}, {total} groups read")
            ids = [engines(parent) for _, parent in hosts]
            if sys.platform == "linux" and (any(not pid.isdigit() for pid in ids) or len(set(ids)) != count):
                raise RuntimeError(f"expected {count} distinct live engine processes, got {ids}")
            print(f"{count} engines, {total} groups read, {physical} physical rows, {column_bytes} bytes, PIDs", *ids)
            report.append((count, groups, total, physical, column_bytes, producers, count))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--servers", type=int, nargs="+", default=[2, 4, 8])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if min(args.servers) < 2 or max(args.servers) > 32:
        parser.error("provide server counts between 2 and 32")
    args.binary = args.binary.resolve(strict=True)
    args.workers = 2  # server() gives each engine half the thread count.
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        results = check(args, Path(tmp).resolve())
    if args.output:
        with args.output.open("x", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(["engines", "file_groups", "groups_read", "physical_rows", "column_bytes", "producers", "owners"])
            writer.writerows(results)
