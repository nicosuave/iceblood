#!/usr/bin/env python3
"""Compare the four rewrite suites with local execution and report worker stages.

Use the queries and PyIceberg fixture generator from tests/rewrites. Resolve
ClickBench ties explicitly on the synthetic data. These are correctness tests.
"""
import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager
import csv
from itertools import zip_longest
import json
import math
import os
from pathlib import Path
import re
import secrets
import struct
import subprocess
import sys
import tempfile

from distributed import engines, reap_engines, server

sys.path.append(sys.path.pop(0))  # Keep concurrent.py from shadowing the standard library.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rewrites"))
import data


def references(node):
    if isinstance(node, dict):
        if node.get("type") == "BASE_TABLE":
            yield node
        for child in node.values():
            yield from references(child)
    elif isinstance(node, list):
        for child in node:
            yield from references(child)


def pinned(folder, queries):
    # Replace just the table tokens. The suites also use table names as column
    # aliases and as qualifiers in expressions. DuckDB records byte offsets.
    paths = {d.name: d / "metadata" / "v1.metadata.json" for d in folder.iterdir() if d.is_dir()}
    with data.duckdb.connect() as con:
        for number, sql in queries.items():
            tree = json.loads(con.execute("SELECT json_serialize_sql(?)", [sql]).fetchone()[0])
            source = sql.encode()
            replacements = {}
            for ref in references(tree):
                name = ref["table_name"].lower()
                if name not in paths:
                    continue  # A common table expression.
                pos = ref["query_location"]
                end = pos + len(name)
                if source[pos:end].lower() != name.encode():
                    raise ValueError(f"Q{number}: expected {name} at byte {pos}")
                path = paths[name].resolve(strict=True).as_posix().replace("'", "''")
                alias = "" if ref["alias"] else f' AS "{name}"'
                replacements[pos] = end, f"'{path}'{alias}".encode()
            if not replacements:
                raise ValueError(f"Q{number}: no table references found")
            for pos, (end, text) in sorted(replacements.items(), reverse=True):
                source = source[:pos] + text + source[end:]
            # Leading SQL comments would be parsed as CLI switches.
            yield number, " " + source.decode()


def ordered_clickbench(sql):
    # Synthetic hits have many equal scores, often straddling a LIMIT or
    # OFFSET. Preserve the benchmark order, then break ties by the whole key.
    group = re.search(r"\bGROUP BY\s+(.+?)\s+(?=HAVING|ORDER BY|LIMIT)", sql, re.I | re.S)
    if group:
        before = re.search(r"\s+LIMIT\s+|;\s*$", sql, re.I)
        at = before.start() if before else len(sql)
        order = ", " if re.search(r"\bORDER BY\b", sql, re.I) else " ORDER BY "
        return sql[:at] + order + group[1] + sql[at:]
    if "ORDER BY EventTime LIMIT" in sql:
        key = "WatchID" if "SELECT *" in sql else "SearchPhrase"
        return sql.replace("ORDER BY EventTime LIMIT", f"ORDER BY EventTime, {key} LIMIT")
    return sql


def metrics(log):
    """Sum completed stages only. A single statement can have several gathers."""
    gathers = re.findall(r"^distributed gather: (\d+) tasks, \d+ files, (\d+) partial rows, (\d+) IPC bytes", log, re.M)
    partitions = re.findall(r"^distributed exchange: (\d+) producers, (\d+) owners, (\d+) input rows, "
                            r"(\d+) spill bytes, (\d+) result rows", log, re.M)
    transfers = re.findall(r"^exchange IPC: (\d+) producer bytes, (\d+) owner bytes, (\d+) retries", log, re.M)
    reductions = re.findall(r"^exchange join aggregate: (\d+) joined rows, (partial|complete) groups$", log, re.M)
    rankings = re.findall(r"^exchange top: (\d+) rows before ranking, at most (\d+) per owner$", log, re.M)
    if len(partitions) != len(transfers) or len(gathers) + len(partitions) != len(
            re.findall(r"^distributed (?:exchange|gather):", log, re.M)):
        raise RuntimeError(f"unrecognized distributed statistics\n{log}")
    counts = [sum(int(row[i]) for row in rows)
              for rows, width in [(gathers, 3), (partitions, 5), (transfers, 3)] for i in range(width)]
    return [*counts, " ".join(mode for _, mode in reductions), sum(int(n) for n, _ in reductions),
            sum(int(n) for n, _ in rankings), " ".join(k for _, k in rankings)]


def chain_metrics(log):
    chains = re.findall(r"^distributed chain: (.+)$", log, re.M)
    relays = re.findall(r"^exchange relay: (\d+) tasks, (\d+) rows, (\d+) bytes, (\d+) IPC bytes$", log, re.M)
    fused = len(re.findall(r"^exchange colocated:", log, re.M))
    if len(relays) + fused != sum(c.count(" -> ") for c in chains):
        raise RuntimeError(f"missing chain boundary statistics\n{log}")
    return [" | ".join(chains), fused, *(sum(int(r[i]) for r in relays) for i in range(4))]


def compare(number, local, remote, allow_q39):
    if local == remote:
        return 0, 0
    # The two ratios in TPC-DS Q39 use STDDEV_SAMP. A different input order
    # can change their last bits. All other cells and row positions must match.
    differences = largest = 0
    for row, (old, new) in enumerate(zip_longest(local.splitlines(), remote.splitlines())):
        if old == new:
            continue
        if not allow_q39 or not row or old is None or new is None:
            raise RuntimeError(f"Q{number}, row {row}: {old!r} != {new!r}")
        for col, (a, b) in enumerate(zip_longest(old.split(","), new.split(","))):
            if a == b:
                continue
            if col not in (4, 9) or a is None or b is None:
                raise RuntimeError(f"Q{number}, row {row}, column {col+1}: {a!r} != {b!r}")
            # Both COVs pass a > 1 predicate. Binary64 is monotone here.
            x, y = float(a), float(b)
            if not (1 < x < math.inf and 1 < y < math.inf):
                raise RuntimeError(f"Q39 unexpected ratios {x}, {y}")
            gap = abs(int.from_bytes(struct.pack(">d", x), "big") - int.from_bytes(struct.pack(">d", y), "big"))
            if gap > 4:
                raise RuntimeError(f"Q39, row {row}, column {col+1}: {gap} ULPs ({a} vs {b})")
            differences += 1
            largest = max(largest, gap)
    if not differences:
        raise RuntimeError(f"Q{number} CSV differs")
    return differences, largest


@contextmanager
def cluster(a, host, root):
    with ExitStack() as stack:
        if a.stream_shuffle:
            from distributed_stream import addresses, worker
            targets = addresses()
            urls = ["http://" + addr for addr in targets]
            roots = [root.with_name(f"worker-{i}") for i in range(2)]
            cpus = sorted(os.sched_getaffinity(0))
            hosts = []
            for i, directory in enumerate(roots):
                directory.mkdir(mode=0o700)
                parent, _ = stack.enter_context(worker(a.binary, host, cpus[i], targets[i], directory, urls, queries=2 if a.pipelined else 1))
                hosts.append((urls[i], parent))
        else:
            roots = []
            extra = ["--exchange-root", root] if a.worker_writes else []
            hosts = [stack.enter_context(server(a, host, extra=extra)) for _ in range(2)]
        yield hosts, [root, *roots]


def check(a, folder):
    tables = folder / a.suite
    tables.mkdir()
    scale = int(a.scale) if a.scale.is_integer() else a.scale
    data.make(a.suite, str(tables), scale=scale, rows=a.rows)
    queries = data.queries(a.suite)
    if a.suite == "clickbench":
        queries = {number: ordered_clickbench(sql) for number, sql in queries.items()}
    root = folder / "exchange"
    root.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    stages = Counter()
    records = []
    split = 0
    with cluster(a, host, root) as (hosts, roots):
        (left, p), (right, q) = hosts
        cmd = [a.binary, "--no-init", "--workers", str(a.workers), "--memory", "1024",
               "--cache-memory", "256", "--stats"]
        flags = ["--distributed", f"{left},{right}", "--exchange-dir", root]
        if a.worker_writes:
            flags.append("--worker-writes")
        if a.stream_shuffle:
            flags.append("--stream-shuffle")
        if a.pipelined:
            flags.append("--pipelined")
        if a.native_batches:
            flags.append("--native-batches")
        if a.incremental_receivers:
            flags.append("--incremental-receivers")
            if a.receiver_memory_mb is not None:
                flags.extend(["--receiver-memory-mb", str(a.receiver_memory_mb)])
        if a.distributed_chains:
            flags.append("--distributed-chains")
        for number, sql in pinned(tables, queries):
            local = subprocess.run([*cmd, sql], env=env, capture_output=True, text=True, timeout=300)
            remote = subprocess.run([*cmd, *flags, sql], env=client, capture_output=True, text=True, timeout=300)
            if local.returncode or remote.returncode or not local.stdout or any(any(path.iterdir()) for path in roots):
                raise RuntimeError(f"Q{number} failed or left files\n{local.stderr}\n{remote.stderr}")
            relaxed = a.q39_roundoff and a.suite == "tpcds" and number == "39"
            diff, gap = compare(number, local.stdout, remote.stdout, relaxed)
            done = re.findall(r"^distributed (exchange|gather): .*?\((\w+)\)$", remote.stderr, re.M)
            kinds = [".".join(s) for s in done]
            expected = sum(k == "exchange" for k, _ in done) if a.worker_writes else 0
            if remote.stderr.count("exchange worker writes:") != expected:
                raise RuntimeError(f"Q{number} unexpected worker placement\n{remote.stderr}")
            if a.stream_shuffle and remote.stderr.count("exchange stream:") != expected:
                raise RuntimeError(f"Q{number} missing direct shuffle\n{remote.stderr}")
            if a.native_batches and remote.stderr.count("exchange native:") != expected:
                raise RuntimeError(f"Q{number} missing native exchange statistics\n{remote.stderr}")
            if a.incremental_receivers:
                for line in remote.stderr.splitlines():
                    if line.startswith("exchange receiver:"):
                        print(f"Q{number} {line}")
            split += bool(kinds)
            stages.update(kinds)
            rows = len(remote.stdout.splitlines()) - 1
            boundaries = chain_metrics(remote.stderr) if a.distributed_chains else []
            if a.pipelined:
                stages_run = remote.stderr.count("exchange pipeline:")
                barriers = remote.stderr.count("exchange barrier:")
                if not (expected <= stages_run + barriers <= expected + remote.stderr.count("exchange relay:")):
                    raise RuntimeError(f"Q{number} missing pipeline statistics\n{remote.stderr}")
                boundaries.extend([stages_run, barriers])
            records.append([a.suite, a.scale, a.rows, number, rows, " ".join(kinds) or "local",
                            *metrics(remote.stderr), *boundaries, diff, gap])
            print(f"Q{number:>2} {rows:5} rows", ", ".join(kinds) or "local")
            if diff:
                print(f"  {diff} ratios differed, maximum {gap} ULPs")
        print("engine PIDs", engines(p), engines(q))
    expected = {"tpch": 22, "tpcds": 99, "clickbench": 43, "events": 11}
    if len(queries) != expected[a.suite] or not split:
        raise RuntimeError("expected the full suite and at least one worker stage")
    if a.suite in ("tpch", "tpcds") and not stages["exchange.join"]:
        raise RuntimeError("expected at least one partitioned join")
    exact = sum(row[-2] == 0 for row in records)
    print(f"Matched {len(queries)} queries ({exact} exact), {split} used workers at SF {a.scale}, "
          f"{a.rows or 'unlimited'} rows per file")
    print(dict(stages))
    if a.output:
        with a.output.open("x", newline="") as out:
            writer = csv.writer(out, lineterminator="\n")
            additional = ["chains", "colocated", "relay_tasks", "relay_rows", "relay_bytes", "relay_ipc_bytes"] if a.distributed_chains else []
            if a.pipelined:
                additional.extend(["pipeline_stages", "barrier_exchanges"])
            writer.writerow(["suite", "scale", "rows_per_file", "query", "result_rows", "stages", "gather_tasks",
                             "gather_rows", "gather_ipc_bytes", "producers", "owners", "input_rows",
                             "parquet_bytes", "owner_rows", "producer_ipc_bytes", "owner_ipc_bytes", "exchange_retries",
                             "join_aggregates", "rows_before_join_aggregate", "rows_before_ranking", "owner_limits",
                             *additional, "different_ratios", "max_ulps"])
            writer.writerows(records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--native-batches", action="store_true")
    parser.add_argument("--receiver-memory-mb", type=int)
    parser.add_argument("--incremental-receivers", action="store_true")
    parser.add_argument("--pipelined", action="store_true", help="enable direct shuffle with early consumers")
    parser.add_argument("--stream-shuffle", action="store_true", help="use two workers with separate exchange roots (Linux)")
    parser.add_argument("--worker-writes", action="store_true")
    parser.add_argument("--distributed-chains", action="store_true", help="enable worker writes and consecutive operators")
    parser.add_argument("--suite", choices=data.SUITES, default="tpch")
    parser.add_argument("--scale", type=float)
    parser.add_argument("--rows", type=int, help="rows per file, or zero for one file per table (events has fixed files)")
    parser.add_argument("--output", type=Path, help="write placement, row counts and exchange traffic to a new CSV")
    parser.add_argument("--q39-roundoff", action="store_true", help="allow up to 4 ULPs only in TPC-DS Q39's two COVs")
    args = parser.parse_args()
    if args.receiver_memory_mb is not None:
        args.incremental_receivers = True
    if args.incremental_receivers:
        args.native_batches = args.pipelined = True
    if args.pipelined or args.native_batches:
        args.stream_shuffle = True
    if args.distributed_chains or args.stream_shuffle:
        args.worker_writes = True
    if args.scale is None:
        args.scale = 0.01 if args.suite == "tpch" else 1.0
    if args.rows is None:
        args.rows = 15_000 if args.suite == "tpch" else 0
    if args.suite == "clickbench" and not args.scale.is_integer():
        parser.error("ClickBench needs an integer scale")
    if args.rows < 0 or args.scale <= 0:
        parser.error("need positive scale and a nonnegative row count")
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as directory:
        check(args, Path(directory).resolve())
