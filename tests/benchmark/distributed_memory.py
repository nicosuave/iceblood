#!/usr/bin/env python3
"""Compare local, Parquet receivers and 64 MiB buffered receivers.

    python3 tests/benchmark/distributed_memory.py ./incremental ./iceblood --output memory.csv

Same workloads and CPU placement as distributed_receiver.py. The first
execution warms the process. Counters describe the last execution.
"""
import re

import distributed_native as native
import distributed_pipeline as pipeline
import distributed_receiver as receiver
import distributed_stream as stream


MEMORY = ["memory_blocks", "memory_bytes", "spill_blocks", "spill_bytes"]


def collect(mode, key, rows, counts, log):
    values = receiver.stats("incremental" if mode == "memory" else mode, key, rows, counts, log)
    lines = re.findall(r"^exchange memory: (.*)$", log, re.M)
    if mode != "memory":
        if lines:
            raise RuntimeError(f"unexpected buffered exchange for {mode}")
        return values + [""] * len(MEMORY)
    pattern = rf"{key}, (\d+) blocks, (\d+) bytes, (\d+) spilled blocks, (\d+) spilled bytes"
    match = re.fullmatch(pattern, lines[0]) if len(lines) == 1 else None
    if not match:
        raise RuntimeError(f"missing buffered exchange for {key}\n{log}")
    blocks, size, spills, spilled = map(int, match.groups())
    if blocks != values[-2] or not size or spills or spilled:
        raise RuntimeError(f"expected all early blocks in memory for {key}\n{log}")
    return values + [blocks, size, spills, spilled]


def measure(a, folder, writer):
    pipeline.measure(a, folder, writer, ("incremental", "memory"), collect, workload=receiver.queries)


if __name__ == "__main__":
    fields = ["shuffle_bytes" if f == "parquet_bytes" else f for f in pipeline.STATS]
    stream.benchmark(__doc__, "release with --incremental-receivers", "release with --receiver-memory-mb",
                     ["group", "join"], [*fields, *native.NATIVE, *receiver.RECEIVER, *MEMORY,
                                         "engines_a", "engines_b"], measure)
