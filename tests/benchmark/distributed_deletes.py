#!/usr/bin/env python3
"""Check equality deletes and deletion vectors on three servers, including a join of both tables.

    python3 tests/benchmark/distributed_deletes.py ./iceblood

The equality delete fixture uses PyIceberg and PyArrow from tests/requirements.txt.
"""
import argparse
from contextlib import ExitStack
from itertools import zip_longest
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

from distributed import engines, invoke, reap_engines, server, snapshot
from distributed_exchange import gateway
from distributed_stream import MARKER, gateway as fragment_gateway

sys.path.append(sys.path.pop(0))  # Keep concurrent.py here from shadowing the standard library.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "oracles"))
from tables import equality_delete


def fixtures(a, env, folder, version):
    folder.mkdir()

    def write(sql):
        run, _ = invoke(a.binary, env, sql, a.workers, folder=folder)
        return run.stdout.splitlines()[1:]

    def insert(start, end):
        return ("INSERT INTO t SELECT i, CASE WHEN i>=4096 AND i%13<>0 THEN i%17 END "
                f"FROM range({start},{end}) r(i)")

    # Each worker gets 4096 positions. Neither query projects the equality key.
    n = 12288
    write(f"""CREATE TABLE t (id BIGINT, d BIGINT) WITH ('format-version'='{version}',
          'write.parquet.row-group-size-bytes'='8192', 'write.parquet.compression-codec'='none',
          'iceblood.parquet.delta-encodings'='false');""" + insert(0, n))
    if write("SELECT count(*) FROM t WHERE id <> file_row_number") != ["0"]:
        raise RuntimeError("expected id to match physical position in the initial file")
    before = snapshot(folder)
    if version == 2:
        # NULL matches NULL in equality deletes. The entire first producer has no output.
        keys = [None, 2, 3, 7]
        equality_delete(folder / "t", "d", keys)
        gone = {i for i in range(n) if i < 4096 or i % 13 == 0 or i % 17 in keys}
        expected = f"2,PARQUET,{len(keys)}"
    else:
        # First and last positions of each split, including both sides of each boundary.
        gone = {0, 4095, 4096, 8191, 8192, n - 1}
        write("DELETE FROM t WHERE id IN (" + ",".join(map(str, sorted(gone))) + ")")
        expected = f"1,PUFFIN,{len(gone)}"
    files = write("SELECT content,file_format,record_count FROM t.delete_files")
    if files != [expected]:
        raise RuntimeError(f"expected {expected} in delete_files, got {files}")
    deleted = snapshot(folder)

    # Three whole files. New rows with deleted keys must survive the older equality delete.
    write(insert(n, n + 1000) + ";" + insert(n + 1000, n + 2000))
    return {
        "appended": (snapshot(folder), set(range(n + 2000)) - gone),
        "deleted": (deleted, set(range(n)) - gone),
        "pinned": (before, set(range(n))),
    }


def physical_ranges(a, env, proxies):
    # Replay the actual producer SQL with --stats. The coordinator only reports
    # rows transferred and cannot tell which Parquet groups a worker decoded.
    seen = set()
    for proxy in proxies:
        sql = proxy.scans[-1][1]
        found = re.search(r"t.file_row_number >= (\d+) AND t.file_row_number < (\d+)", sql)
        if not found:
            raise RuntimeError(f"missing position range in {sql}")
        lo, hi = map(int, found.groups())
        seen.add((lo, hi))
        run, _ = invoke(a.binary, env, sql, a.workers)
        stats = re.search(r"groups: (\d+), groups_pruned: (\d+)", run.stderr)
        if not stats or not 0 < int(stats[2]) < int(stats[1]):
            raise RuntimeError(f"expected physical pruning\n{run.stderr}")
        if sorted(int(row.split(",")[0]) for row in run.stdout.splitlines()[1:]) != list(range(lo, hi)):
            raise RuntimeError(f"wrong positions from [{lo}, {hi})")
        print(f"ok [{lo}, {hi}) pruned {stats[2]} of {stats[1]} row groups")
    # The cuts lie within row groups where that makes the shares even.
    spans = sorted(seen)
    if len(spans) != 3 or spans[0][0] != 0 or spans[-1][1] != 12288 or any(x[1] != y[0] for x, y in zip(spans, spans[1:])):
        raise RuntimeError(f"unexpected split {seen}")


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    root = folder / "exchange"
    root.mkdir()
    equality = fixtures(a, env, folder / "equality", 2)
    vectors = fixtures(a, env, folder / "vectors", 3)
    extra = ["--exchange-root", root] if a.native_fragments else []
    flags = ["--worker-writes", "--typed-fragments", "--native-fragments"] if a.native_fragments else []
    programs = []

    def record(owner, path, body, headers):
        if path == "/v1/query" and body.startswith(MARKER):
            task = json.loads(body[len(MARKER):])
            if task.get("operators") and not task["statement"] and not task["fragment"]["sql"]:
                programs.append(task["operators"])
        return False

    def expect(name, sql, rows, inputs, kind, files=None):
        local, _ = invoke(a.binary, env, sql, a.workers)
        for i, (want, got) in enumerate(zip_longest(rows, local.stdout.splitlines()[1:]), 1):
            if want != got:
                raise RuntimeError(f"{name} row {i}: expected {want!r}, got {got!r}")
        if kind == "group":
            gather, _ = invoke(a.binary, client, sql, a.workers, urls)
            marker = rf"^distributed gather: 3 tasks, {files} files, {inputs} partial rows, \d+ IPC bytes \(aggregate\)$"
            if gather.stdout != local.stdout or not re.search(marker, gather.stderr, re.M):
                raise RuntimeError(f"{name} gather result or placement mismatch\n{gather.stderr}")
        cmd = [a.binary, "--no-init", "--workers", str(a.workers), "--memory", "1024", "--cache-memory", "256",
               "--stats", "--distributed", ",".join(urls), "--exchange-dir", root, *flags, sql]
        programs.clear()
        run = subprocess.run(cmd, capture_output=True, text=True, env=client, timeout=90)
        producers = 6 if kind == "join" else 3
        marker = (rf"^distributed exchange: {producers} producers, 3 owners, {inputs} input rows, "
                  rf"[1-9]\d* spill bytes, {len(rows)} result rows \({kind}\)$")
        if run.returncode or run.stdout != local.stdout or not re.search(marker, run.stderr, re.M) or any(root.iterdir()):
            raise RuntimeError(f"{name} exchange result, placement or cleanup mismatch\n{run.stderr}")
        if a.native_fragments:
            if len(programs) != producers:
                raise RuntimeError(f"{name} expected {producers} bound scans, saw {len(programs)}")
            if files == 1 or kind == "join":
                spans = sorted((p["start"], p["end"]) for p in programs)
                expected = [(i, i + 4096) for i in (0, 4096, 8192) for _ in range(producers // 3)]
                if spans != expected:
                    raise RuntimeError(f"{name} unexpected physical spans {spans}")
        print("ok", name, f"{producers} producers, 3 owners, {inputs} input rows, {len(rows)} result rows")

    with ExitStack() as stack:
        hosts = [stack.enter_context(server(a, host, extra=extra)) for _ in range(3)]
        if a.native_fragments:
            urls = [stack.enter_context(fragment_gateway(url.removeprefix("http://"), i, root, cut=record))
                    for i, (url, _) in enumerate(hosts)]
        else:
            proxies = [stack.enter_context(gateway(url, root)) for url, _ in hosts]
            urls = [proxy.url for proxy in proxies]
        for label, versions in [("equality", equality), ("vector", vectors)]:
            for stage, (table, live) in versions.items():
                sql = f"SELECT id,count(*) FROM {table} GROUP BY id ORDER BY id"
                expect(f"{label} {stage}", sql, [f"{i},1" for i in sorted(live)], len(live), "group",
                       files=3 if stage == "appended" else 1)
                if stage == "pinned" and label == "equality" and not a.native_fragments:
                    physical_ranges(a, env, proxies)
        left, l_ids = equality["deleted"]
        right, r_ids = vectors["deleted"]
        sql = f"SELECT l.id,r.id FROM {left} l JOIN {right} r ON l.id=r.id ORDER BY l.id,r.id"
        expect("equality join vector", sql, [f"{i},{i}" for i in sorted(l_ids & r_ids)], len(l_ids) + len(r_ids), "join")
        print("engine PIDs", *(engines(pid) for _, pid in hosts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--native-fragments", action="store_true", help="require bound scan programs on every producer")
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as directory:
        check(args, Path(directory).resolve())
