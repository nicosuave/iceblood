#!/usr/bin/env python3
"""Compare single-node, pipelined shuffle and native batches on identical CPU sets.

    python3 tests/benchmark/distributed_native.py ./pipelined ./iceblood --output native.csv

Both distributed modes use two query slots on each one-CPU worker and the same
sealed partitions. Counts are for the last run of each invocation, including
repartitions. 'sent_before_end' counts batches with an acknowledged block
while the producer query was still active. Use the default sizes or larger.
Tiny fixtures can return a completed table and fail the live-row check.
"""
import re

import distributed_pipeline as pipeline
import distributed_stream as stream
import distributed_chains as chains

NATIVE = ["native_batches", "live_rows", "tail_rows", "sent_before_end"]


def collect(mode, key, rows, counts, log):
    values = pipeline.stats("pipelined" if mode == "native" else mode, key, rows, counts, log)
    metrics = re.findall(r"^exchange native: (\d+) batches, (\d+) live rows, (\d+) tail rows, (\d+) sent before end$", log, re.M)
    if mode != "native":
        if metrics:
            raise RuntimeError(f"unexpected native plan for {key} in {mode}")
        return values + [""] * len(NATIVE)
    if len(metrics) != 1:
        raise RuntimeError(f"expected a native exchange for {key}\n{log}")
    batches, live, tail, sent = map(int, metrics[0])
    totals = dict(zip(pipeline.STATS, values))
    expected = int(totals["input_rows"]) + int(totals["relay_rows"] or 0)
    if live + tail != expected or live < int(totals["input_rows"]) or not 0 < batches <= live or sent > batches:
        raise RuntimeError(f"missing or inconsistent native batches for {key}\n{log}")
    return values + [batches, live, tail, sent]


def measure(a, folder, writer):
    pipeline.measure(a, folder, writer, ("pipelined", "native"), collect)


if __name__ == "__main__":
    stream.benchmark(__doc__, "previous release with --pipelined", "new release with --native-batches",
                     [*pipeline.SINGLE, *chains.queries("t")],
                     [*pipeline.STATS, *NATIVE, "engines_a", "engines_b"], measure)
