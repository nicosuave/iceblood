#!/usr/bin/env python3
"""Compare local, direct shuffle and pipelined execution on the same snapshot.

    python3 tests/benchmark/distributed_pipeline.py ./previous ./iceblood --output pipeline.csv

Linux with procfs, taskset and prlimit. Both distributed modes have two persistent
workers, each with two query slots on one CPU and a private exchange directory.
The coordinator shares a CPU with one worker, alternating sides. Six rounds
cover all run orders. Each CLI runs one warm-up and --repeat warm executions.
CSV counters describe the last execution. Early rows count inputs per stage,
so their sum includes rows repartitioned in a chain. Overlap counts early tasks
scheduled while producers were in flight.
"""
from contextlib import ExitStack
import os
import re
import secrets
from statistics import median

from distributed import snapshot
import distributed_chains as chains
from distributed_constrained import exchange_table
import distributed_stream as stream


SINGLE = ["group", "join", "window"]
COUNTERS = ["early_tasks", "late_tasks", "early_rows", "overlapped"]
# DISTINCT can insert a fourth operator in join -> group -> window.
STATS = (stream.STATS + ["pipeline_stages", *COUNTERS]
         + [f"pipeline_{i}_{name}" for i in range(1, 5) for name in ["kind", *COUNTERS]])


def stats(mode, key, rows, counts, log):
    values = stream.stats(mode, key, rows, counts, log)
    lines = re.findall(r"^exchange pipeline: (.*)$", log, re.M)
    if mode != "pipelined":
        if lines:
            raise RuntimeError(f"unexpected pipeline in {mode}\n{log}")
        return values + [""] * (len(STATS) - len(values))

    totals = dict(zip(stream.STATS, values))
    ops = (totals["chain"] or key).split(" -> ")
    if len(lines) != len(ops) or (totals["chain"] and not totals["before_top"]):
        raise RuntimeError(f"{key}: expected pipelined {ops} with owner LIMIT\n{log}")
    stages = []
    for i, (op, line) in enumerate(zip(ops, lines)):
        inputs = totals[f"relay_{i}_rows"] if i else totals["input_rows"]
        match = re.fullmatch(rf"{op}, 2 early tasks, 2 late tasks, (\d+) early rows, ([0-2]) overlapped", line)
        if not match or not 0 < int(match[1]) < inputs:
            raise RuntimeError(f"{key}: invalid pipeline stage {i + 1}\n{log}")
        stages.append((op, 2, 2, int(match[1]), int(match[2])))
    values.append(len(stages))
    values.extend(map(sum, zip(*(stage[1:] for stage in stages))))
    for stage in stages:
        values.extend(stage)
    return values + [""] * (len(STATS) - len(values))


def measure(a, folder, writer, modes_to_compare=("stream", "pipelined"), collect=stats, *, workload=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    files, standalone = exchange_table(a, env, folder)
    table = snapshot(folder)
    if workload is None:
        counts = chains.cardinalities(a, env, table)
        queries = {key: standalone[key] for key in SINGLE}
        queries.update(chains.queries(table))
    else:
        counts = {}
        queries = workload(table, standalone)
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    pools = {"local": (a.binary, [], {}, [])}
    with ExitStack() as stack:
        previous, current = modes_to_compare
        for mode, binary in zip(modes_to_compare, (a.baseline, a.binary)):
            roots = {k: folder / f"{mode}-{k}" for k in ("coordinator", 0, 1)}
            for root in roots.values():
                root.mkdir(mode=0o700)
            targets = stream.addresses()
            urls = ["http://" + addr for addr in targets]
            pids = []
            for i, cpu in enumerate(a.cpus):
                worker = stream.worker(binary, host, cpu, targets[i], roots[i], urls, queries=2)
                pid, engine = stack.enter_context(worker)
                print(f"{mode} CPU {cpu} server {pid} initial engine {engine} {urls[i]}")
                pids.append(pid)
            pools[mode] = binary, urls, roots, pids

        for key in a.queries or queries:
            samples = {mode: [] for mode in pools}
            answer = None
            for i in range(a.rounds):
                modes = list(pools)
                if i % 2:
                    modes.reverse()
                shift = (i // 2) % 3
                for order, mode in enumerate(modes[shift:] + modes[:shift], 1):
                    binary, urls, roots, pids = pools[mode]
                    cpus = [a.cpus[i % 2]] if urls else a.cpus
                    result, times, log = stream.execute(binary, client if urls else env, cpus, mode, urls,
                                                        roots, key, queries[key], a.repeat)
                    counters = collect(mode, key, a.rows, counts, log)
                    if answer is None:  # The first round starts with local execution.
                        answer = result
                    elif result != answer:
                        raise RuntimeError(f"{key} {mode} round {i + 1}: CSV differs from local execution")
                    engines = ["+".join(map(str, stream.pinned_engines(pid, cpu))) for pid, cpu in zip(pids, a.cpus)]
                    samples[mode].extend(times[1:])
                    writer.writerow([a.rows * files, files, key, i + 1, order, mode, "+".join(map(str, cpus)),
                                     *(pids or ["", ""]), *times, *counters, *(engines or ["", ""])])
            local, old, new = [median(s) / 1000 for s in samples.values()]
            print(f"{key} local {local:.3f} ms, {previous} {old:.3f} ms, {current} {new:.3f} ms,"
                  f" {old / new:.2f}x vs {previous}, {local / new:.2f}x vs local")


if __name__ == "__main__":
    stream.benchmark(__doc__, "previous release with --stream-shuffle", "new release with --pipelined",
                     [*SINGLE, *chains.queries("t")], [*STATS, "engines_a", "engines_b"], measure)
