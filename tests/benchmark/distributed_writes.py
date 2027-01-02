#!/usr/bin/env python3
"""Compare coordinator and worker partition writes against local execution.

    python3 tests/benchmark/distributed_writes.py ./previous ./iceblood --output writes.csv

Linux, taskset and prlimit. Both releases use loopback, the same snapshot and
the same two CPUs. Each has its own pair of persistent single-CPU servers.
The coordinator shares a CPU with one server, alternating sides each round.
Local execution uses the new release on both CPUs. The CSV records the first
execution separately, then warm engine times and the last execution's stats.
"""
import argparse
from contextlib import ExitStack
import csv
import os
from pathlib import Path
import re
import secrets
from statistics import median
import subprocess
import tempfile

from distributed import engines, reap_engines, server
from distributed_constrained import exchange_table


STATS = ["producers", "owners", "input_rows", "parquet_bytes", "owner_rows",
         "producer_ipc_bytes", "owner_ipc_bytes", "retries", "worker_writes", "worker_bytes"]


def pinned(cpus):
    return ["taskset", "-c", ",".join(map(str, cpus)), "prlimit", "--as=2147483648"]


def verify(pid, cpu):
    engine = engines(pid)
    if not engine.isdigit() or any(os.sched_getaffinity(p) != {cpu} for p in (pid, int(engine))):
        raise RuntimeError(f"expected server {pid} and one engine ({engine}) pinned to CPU {cpu}")
    return int(engine)


def stats(mode, key, rows, log, *, owners=2):
    stages = re.findall(r"^distributed (?:exchange|gather): (.*)$", log, re.M)
    ipc = re.findall(r"^exchange IPC: (.*)$", log, re.M)
    writes = re.findall(r"^exchange worker writes: (.*)$", log, re.M)
    if mode == "local":
        if stages or ipc or writes:
            raise RuntimeError(f"unexpected distributed stage\n{log}")
        return [""] * len(STATS)

    # Each of four files has every key once. The self-join keeps six pairs per key.
    kind = "join" if key == "join_aggregate" else key
    sources = 2 if kind == "join" else 1
    producers, inputs = 2 * sources, rows * sources
    outputs = {"join_aggregate": owners, "sort": rows}.get(key, 100 * owners)
    stage = (rf"{producers} producers, {owners} owners, {inputs} input rows, "
             rf"([1-9]\d*) spill bytes, {outputs} result rows \({kind}\)")
    partition = re.fullmatch(stage, stages[0]) if len(stages) == 1 else None
    traffic = re.fullmatch(r"(\d+) producer bytes, (\d+) owner bytes, 0 retries", ipc[0]) if len(ipc) == 1 else None
    if not partition or not traffic or "distributed gather:" in log:
        raise RuntimeError(f"{key}: expected one successful exchange without retries\n{log}")
    joined = 6 * (rows // 4)
    if key == "join_aggregate":
        if f"exchange join aggregate: {joined} joined rows, partial groups" not in log:
            raise RuntimeError(f"missing partial join aggregate\n{log}")
    elif key != "sort":
        ranked = {"group": rows // 4, "join": joined, "window": rows}[key]
        if f"exchange top: {ranked} rows before ranking, at most 100 per owner" not in log:
            raise RuntimeError(f"missing owner LIMIT\n{log}")

    spill = int(partition[1])
    sent, received = map(int, traffic.groups())
    worker = mode == "worker"
    expected = [f"{producers} attempts, {spill} bytes"] if worker else []
    # Even the narrowest scan projects two BIGINTs. Worker replies carry only manifests.
    if writes != expected or not sent or not received or (sent < 16 * inputs) != worker:
        raise RuntimeError(f"unexpected {mode} partition writes or IPC volume\n{log}")
    return [producers, owners, inputs, spill, outputs, sent, received, 0,
            producers if worker else 0, spill if worker else 0]


def run(a, env, cpus, mode, urls, root, key, sql):
    binary = a.baseline if mode == "coordinator" else a.binary
    cmd = [*pinned(cpus), binary, "--no-init", "--stats", "--repeat", str(a.repeat + 1),
           "--workers", "2", "--memory", str(512 * len(cpus)), "--cache-memory", str(128 * len(cpus))]
    if urls:
        cmd.extend(["--distributed", ",".join(urls), "--exchange-dir", root])
    if mode == "worker":
        cmd.append("--worker-writes")
    p = subprocess.run([*cmd, sql], capture_output=True, env=env, timeout=300)
    log = p.stderr.decode(errors="replace")
    times = [int(t) for t in re.findall(r"^time_us=(\d+)$", log, re.M)]
    if p.returncode or not p.stdout or len(times) != a.repeat + 1 or any(root.iterdir()):
        raise RuntimeError(f"{key} {mode} failed or left exchange files\n{log}")
    return p.stdout, times, stats(mode, key, a.rows * a.files, log)


def measure(a, folder, root, writer):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    files, queries = exchange_table(a, env, folder)
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    pools = {"local": [], "coordinator": [], "worker": []}
    with ExitStack() as stack:
        for mode, binary in (("coordinator", a.baseline), ("worker", a.binary)):
            extra = ["--engine-memory", "1024"]
            if mode == "worker":
                extra.extend(["--exchange-root", root])
            for cpu in a.cpus:
                args = argparse.Namespace(binary=binary, workers=2)
                url, pid = stack.enter_context(server(args, host, pinned([cpu]), extra))
                engine = verify(pid, cpu)
                print(f"{mode} CPU {cpu} server {pid} engine {engine} {url}")
                pools[mode].append((url, pid, engine))

        for key, sql in queries.items():
            samples = {mode: [] for mode in pools}
            answer = None
            for i in range(a.rounds):
                # Each CPU sees all three rotations. Six rounds cover every permutation.
                modes = list(pools)
                if i % 2:
                    modes.reverse()
                shift = (i // 2) % 3
                for order, mode in enumerate(modes[shift:] + modes[:shift], 1):
                    urls = [url for url, _, _ in pools[mode]]
                    cpus = [a.cpus[i % 2]] if urls else a.cpus
                    result, times, counters = run(a, client if urls else env, cpus, mode, urls, root, key, sql)
                    if answer is None:  # Round one starts with the local query.
                        answer = result
                    elif result != answer:
                        raise RuntimeError(f"{key} {mode} round {i + 1}: CSV differs from local execution")
                    samples[mode].extend(times[1:])
                    pids = [pid for _, pid, _ in pools[mode]] if urls else ["", ""]
                    writer.writerow([a.rows * files, files, key, i + 1, order, mode, "+".join(map(str, cpus)),
                                     *pids, *times, *counters])
            local, old, new = [median(s) / 1000 for s in samples.values()]
            print(f"{key} local {local:.3f} ms, coordinator writes {old:.3f} ms, worker writes {new:.3f} ms,"
                  f" {old / new:.2f}x vs coordinator, {local / new:.2f}x vs local")
        for pool in pools.values():
            for cpu, (_, pid, engine) in zip(a.cpus, pool):
                if verify(pid, cpu) != engine:
                    raise RuntimeError(f"engine {engine} restarted")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("baseline", type=Path, help="previous release with coordinator partition writes")
    parser.add_argument("binary", type=Path, help="new release with --worker-writes")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cpus", type=int, nargs=2, default=sorted(os.sched_getaffinity(0))[:2])
    parser.add_argument("--sizes", type=int, nargs="+", default=[70000, 700000], help="rows per file")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--repeat", type=int, default=5)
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
                         "first_us", *[f"warm_{i+1}_us" for i in range(a.repeat)], *STATS])
        for a.rows in a.sizes:
            with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as root:
                measure(a, Path(folder).resolve(), Path(root).resolve(), writer)
                out.flush()


if __name__ == "__main__":
    main()
