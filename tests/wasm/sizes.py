"""Report the transfer size of each module that the browser will load."""
import gzip
import os
from pathlib import Path
import sys

lines = ["| Module | Bytes | Gzip bytes |", "| --- | ---: | ---: |"]
for arg in sys.argv[1:]:
    path = Path(arg)
    data = path.read_bytes()
    if data[:4] != b"\x00asm":
        raise ValueError(f"{path} has no WebAssembly header")
    packed = gzip.compress(data, compresslevel=6, mtime=0)
    lines.append(f"| {path.name} | {len(data):,} | {len(packed):,} |")
report = "\n".join(lines) + "\n"
print(report)
if summary := os.getenv("GITHUB_STEP_SUMMARY"):
    with open(summary, "a") as out:
        print(report, file=out)
