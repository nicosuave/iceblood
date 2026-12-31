#!/usr/bin/env python3
"""Check buffered exchange across two engine processes, including forced disk spill.

    python3 tests/benchmark/distributed_memory_tests.py ./iceblood
"""
import argparse
from functools import partial
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Event

from distributed_receiver_tests import Probe, check, reap_engines


class Buffered(Probe):
    def __init__(self, root, hold, lose, *, mb):
        super().__init__(root, lose=lose)
        self.mb = mb
        self.gate = hold
        self.applied = Event()
        self.sealed = Event()
        self.files = set()
        self.queries = set()
        self.size = 0

    def reply(self, owner, path, body, headers):
        if path.endswith("/open"):
            self.queries.add(path)
        if owner == 0 and "/begin/0/" in path:
            self.attempt = path.split("/")[-1]
        if owner == 0 and path.endswith(f"/pull/0/{self.attempt}/0/1"):
            self.applied.set()
        if owner == 0 and "/seal/0/" in path:
            self.sealed.set()
        if self.mb == 1 and self.gate and owner == 0 and "/pull/" in path:
            # Let producer zero fill the inbox before returning the first pull.
            if not self.sealed.wait(12):
                self.errors.append(RuntimeError("producer blocked on the receiver"))
        if path.endswith("/memory"):
            self.live.append(path)
            self.size += len(body)
            if not body.startswith(b"IBR1"):
                self.errors.append(RuntimeError("expected native receiver data"))
            if owner == 0:
                _, _, _, query, _, index, attempt, dest, run, _ = path.split("/")
                folder = self.root / f"iceblood-shuffle-{query}" / f"p{index}-{attempt}" / "runs"
                base = folder / f"{dest}-{run}"
                if base.with_suffix(".done").exists() or base.with_suffix(".parquet").exists():
                    self.errors.append(RuntimeError(f"unexpected Parquet publication at {base}"))
                if base.with_suffix(".bin").exists():
                    self.files.add(path)
                if self.mb == 64 and self.gate and index == run == "0":
                    # No producer seal can precede this ACK. A pull of run one
                    # acknowledges execution of run zero by the owner engine.
                    if not self.applied.wait(12):
                        self.errors.append(RuntimeError("no progress while holding the first block ACK"))
        return super().reply(owner, path, body, headers)

    def verify(self, kind, log):
        if self.errors:
            raise self.errors[0]
        if kind == "capacity":
            if (len(self.queries) != 2 or sorted(self.receivers) != [0, 1]
                    or log.count("exchange memory: capacity decline, retry on disk") != 1
                    or "12800000 rows before ranking" not in log):
                raise RuntimeError(f"expected exactly one fresh disk exchange\n{log}")
            return
        super().verify(kind, log)
        if self.lose or kind in ("one slot", "DISTINCT"):
            return
        match = re.search(rf"^exchange memory: {kind}, (\d+) blocks, (\d+) bytes, "
                          r"(\d+) spilled blocks, (\d+) spilled bytes$", log, re.M)
        if not match:
            raise RuntimeError(f"missing receiver memory counts\n{log}")
        blocks, size, spills, spilled = map(int, match.groups())
        if blocks + spills != len(self.live) or size + spilled != self.size:
            raise RuntimeError(f"wrong receiver memory counts\n{log}")
        if self.mb == 64 and (self.files or spilled or not blocks or self.gate and not self.applied.is_set()):
            raise RuntimeError(f"expected in-memory handoff\n{log}")
        if self.mb == 1 and self.gate and not (self.files and spills and spilled and blocks):
            raise RuntimeError(f"expected mixed queue and disk input\n{log}")
        print("ok", match[0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    for limit in (0, 1, 65):
        denied = subprocess.run([args.binary, "--no-init", "--receiver-memory-mb", str(limit), "SELECT 1"],
                                capture_output=True, timeout=10)
        if not denied.returncode or b"--receiver-memory-mb needs" not in denied.stderr:
            raise RuntimeError("missing memory option validation")
    for mb in (64, 1):
        with reap_engines(), tempfile.TemporaryDirectory() as tmp:
            check(args, Path(tmp).resolve(), partial(Buffered, mb=mb), ("--receiver-memory-mb", str(mb)))
