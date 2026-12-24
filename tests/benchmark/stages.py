"""stages.py BINARY QUERY.sql [WORKERS]: where the CPU time of a query goes, and where cores wait while a serial part runs. Needs Linux `perf` (or its
path in $PERF) and a binary built with `--symbols`. Prints ms of CPU per run by package and by function, and the idle time of the other cores by the
function that ran meanwhile, sampled per half millisecond. The data cache is off."""
import collections
import os
import re
import subprocess
import sys
import tempfile

PERF, RUNS, HZ, SLOT = os.environ.get("PERF", "perf"), 8, 4000, 0.0005
binary, query, workers = sys.argv[1], open(sys.argv[2]).read(), int(sys.argv[3]) if len(sys.argv) > 3 else 1


def name(line):
    parts = line.split(None, 1)
    if len(parts) < 2:
        return "?"
    s = re.sub(r"\$[0-9a-f]{20,}.*|_[0-9a-f]{20,}.*", "", parts[1].rsplit(" (", 1)[0]).replace("blood$", "")
    return ("kernel " + s) if "kernel" in line.rsplit("(", 1)[-1] else s


def package(f):
    if f.startswith("kernel "):
        return "kernel"
    if "zstd" in f:
        return "zstd"
    m = re.match(r"(parquet|scan|exec|engine|iceberg|objstore)_", f)
    return m[1] if m else "other"


with tempfile.TemporaryDirectory() as d:
    subprocess.run([PERF, "record", "-e", "cpu-clock", "-g", "-F", str(HZ), "-o", f"{d}/p", binary, "--no-init", "--cache-memory", "0", "--workers", str(workers),
                    "--repeat", str(RUNS), query], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    text = subprocess.run([PERF, "script", "-i", f"{d}/p", "-F", "tid,time,ip,sym,dso"], capture_output=True, text=True).stdout
packages, functions, idle, slots = collections.Counter(), collections.Counter(), collections.Counter(), collections.defaultdict(list)
for block in text.split("\n\n"):
    lines = block.strip().split("\n")
    m = re.match(r"\s*(\d+)\s+([\d.]+):", lines[0])
    if not m or len(lines) < 2:
        continue
    stack = [name(x) for x in lines[1:]]
    packages[package(stack[0])] += 1
    functions[stack[0]] += 1
    slots[int(float(m[2]) / SLOT)].append((m[1], stack))
for k in range(min(slots), max(slots) + 1):
    came = slots.get(k, [])
    free = workers - min(workers, len({t for t, _ in came}))
    if free and came:
        ours = [f for f in came[0][1] if package(f) not in ("other", "kernel") or f.startswith("__blood")]
        idle[" < ".join((ours or came[0][1])[:3])] += free
for title, counts, ms, most in (("CPU by package", packages, 1000 / HZ, 12), ("CPU by function", functions, 1000 / HZ, 25), ("Idle cores during", idle, SLOT * 1000, 20)):
    print(f"\n{title}, ms a run")
    for f, n in counts.most_common(most):
        print(f"{n * ms / RUNS:8.1f}  {f}")
