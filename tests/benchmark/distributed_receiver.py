#!/usr/bin/env python3
"""Compare local execution, native batches and incremental receivers.

    python3 tests/benchmark/distributed_receiver.py ./native ./iceblood --output receiver.csv

Linux with procfs, taskset and prlimit. All modes share two CPUs and a four-file
snapshot. Each distributed mode pins two persistent workers to one CPU each.
The coordinator alternates CPUs. Six rounds cover all orders. Each invocation
runs one warm-up and --repeat timed executions. Counters describe the last
execution. Receiver counters cover the two early tasks only. Each operator must
consume a block before the seal in at least one sample across all sizes.
"""
import re

import distributed_native as native
import distributed_pipeline as pipeline
import distributed_stream as stream


RECEIVER = ["receiver_tasks", "receiver_rows", "receiver_blocks", "before_seal"]


def queries(table, standalone):
    return {
        "group": f"SELECT k,count(*),min(x),max(x) FROM {table} GROUP BY k ORDER BY count(*) DESC,k LIMIT 100",
        "join": standalone["join"],
    }


def stats(mode, key, rows, counts, log):
    incremental = mode == "incremental"
    values = native.collect("native" if incremental else mode, key, rows, counts, log)
    lines = re.findall(r"^exchange receiver: (.*)$", log, re.M)
    if not incremental:
        if lines:
            raise RuntimeError(f"unexpected receiver for {key} in {mode}\n{log}")
        return values + [""] * len(RECEIVER)

    totals = dict(zip(pipeline.STATS, values))
    pattern = (rf"{key}, {totals['early_tasks']} tasks, {totals['early_rows']} rows, "
               rf"(\d+) blocks, (\d+) before seal")
    match = re.fullmatch(pattern, lines[0]) if len(lines) == 1 else None
    if not match:
        raise RuntimeError(f"expected incremental receivers for both early {key} tasks\n{log}")
    blocks, before = map(int, match.groups())
    if not 0 < blocks < totals["stream_blocks"] or blocks > totals["early_rows"] or before > blocks:
        raise RuntimeError(f"inconsistent receiver block counts for {key}\n{log}")
    return values + [totals["early_tasks"], totals["early_rows"], blocks, before]


def main():
    early = {}

    def collect(mode, key, rows, counts, log):
        values = stats(mode, key, rows, counts, log)
        if mode == "incremental":
            early[key] = early.get(key, 0) + values[-1]
        return values

    def measure(a, folder, writer):
        pipeline.measure(a, folder, writer, ("native", "incremental"), collect, workload=queries)

    stream.benchmark(__doc__, "previous release with --native-batches", "new release with --incremental-receivers",
                     ["group", "join"], [*pipeline.STATS, *native.NATIVE, *RECEIVER, "engines_a", "engines_b"], measure)
    for key, blocks in early.items():
        if not blocks:
            raise RuntimeError(f"no {key} blocks consumed before seal across all rounds and sizes")


if __name__ == "__main__":
    main()
