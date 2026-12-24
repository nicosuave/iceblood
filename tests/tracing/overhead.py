"""overhead.py BEFORE AFTER LAKE QUERIES: what recording costs, off and on.

Runs each file of QUERIES with the build BEFORE, with AFTER, and with AFTER sending traces to a server that takes them, in turns.
Prints the least CPU and wall time a run took, summed over the queries, and the median of the rounds' totals."""
import glob, os, re, resource, statistics, subprocess, sys

from sink import Sink

before, after, lake, queries = sys.argv[1:]
rounds, repeat = int(os.environ.get("ROUNDS", 6)), 3
plain = {k: v for k, v in os.environ.items() if not k.startswith(("OTEL_", "TRACE"))}
ways = {"before": (before, plain), "after, off": (after, plain), "after, traced": (after, {**plain, "OTEL_EXPORTER_OTLP_ENDPOINT": Sink().url})}
files = sorted(glob.glob(f"{queries}/*.sql"))
wall, cpu = {w: {f: [] for f in files} for w in ways}, {w: {f: [] for f in files} for w in ways}


def used():
    u = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (u.ru_utime + u.ru_stime) * 1000


for n in range(rounds):
    for f in files:
        turn = list(ways.items())
        for name, (binary, env) in turn[n % 3:] + turn[:n % 3]:
            t = used()
            p = subprocess.run([binary, "--no-init", "--workers", "4", "--repeat", str(repeat), "--folder", lake, "--file", f], capture_output=True, text=True, env=env)
            if p.returncode: sys.exit(f"{name} {f}: {p.stderr[:300]}")
            cpu[name][f].append((used() - t) / repeat)
            wall[name][f].append(min(int(x) / 1000 for x in re.findall(r"time_us=(\d+)", p.stderr)))
for what, of in (("wall", wall), ("CPU", cpu)):
    base = {}
    for name in ways:
        least, middle = sum(min(v) for v in of[name].values()), statistics.median(sum(v[n] for v in of[name].values()) for n in range(rounds))
        base = base or {"least": least, "middle": middle}
        print(f"{what:4}  {name:14} best {least:7.0f} ms ({100 * (least / base['least'] - 1):+.1f}%)   median {middle:7.0f} ms ({100 * (middle / base['middle'] - 1):+.1f}%)")
