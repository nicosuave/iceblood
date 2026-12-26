#!/usr/bin/env python3
"""Compares builds of iceblood query by query on local Parquet files, to find plans that became worse.

    builds.py LAKE QUERIES NAME=BINARY NAME=BINARY .. [--rounds N] [--only 14,78] [--workers N]

LAKE has a directory or file for each table, and QUERIES a file N.sql for each query, whose table names are read there. Each run is
a new process, the builds take turns, and the medians of wall and CPU time are printed with the largest changes last. A query whose
rows differ between the builds is named too: sums of doubles may differ in the last digits. A build that fails a query ends the run.
"""

import argparse
import os
import resource
import statistics
import subprocess
import time


def run(command):
    before, begin = resource.getrusage(resource.RUSAGE_CHILDREN), time.monotonic()
    done = subprocess.run(command, capture_output=True, text=True)
    wall, after = time.monotonic() - begin, resource.getrusage(resource.RUSAGE_CHILDREN)
    rows = sorted(line for line in done.stdout.splitlines() if not line.startswith("time_us="))
    if done.returncode != 0:
        raise SystemExit(f"{command[0]} {command[-1]}: {done.stderr.strip()[:200]}")
    return wall * 1000, (after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime) * 1000, rows


def main():
    a = argparse.ArgumentParser()
    a.add_argument("lake")
    a.add_argument("queries")
    a.add_argument("builds", nargs="+", metavar="NAME=BINARY")
    a.add_argument("--rounds", type=int, default=3)
    a.add_argument("--only", default="")
    a.add_argument("--workers", default="")
    o = a.parse_args()
    builds = [b.split("=", 1) for b in o.builds]
    names = o.only.split(",") if o.only else sorted((f[:-4] for f in os.listdir(o.queries) if f.endswith(".sql")), key=lambda n: (len(n), n))
    more = ["--workers", o.workers] if o.workers else []
    times, rows, table = {}, {}, []
    for k in range(o.rounds):
        for q in names:
            for name, binary in builds if k % 2 == 0 else builds[::-1]:
                wall, cpu, out = run([binary, "--no-init", "--folder", o.lake, *more, "--file", os.path.join(o.queries, f"{q}.sql")])
                times.setdefault((q, name), []).append((wall, cpu))
                rows.setdefault(q, {})[name] = out
    for q in names:
        medians = [[statistics.median(x[i] for x in times[q, name]) for i in (0, 1)] for name, _ in builds]
        table.append((q, medians))
    first = builds[0][0]
    table.sort(key=lambda t: abs(t[1][-1][0] - t[1][0][0]))
    print("query".ljust(8) + "".join(f"{name:>10} ms {'CPU ms':>8}" for name, _ in builds))
    for q, medians in table:
        print(q.ljust(8) + "".join(f"{wall:>13.1f} {cpu:>8.1f}" for wall, cpu in medians))
    for i, (name, _) in enumerate(builds):
        ratio = statistics.geometric_mean(m[0][0] / m[i][0] for _, m in table)
        print(f"{name}: {sum(m[i][0] for _, m in table):.0f} ms in all, {ratio:.3f}x of {first} in geomean")
    differ = [q for q in names if any(rows[q][name] != rows[q][first] for name, _ in builds)]
    print("other rows:", ", ".join(differ) or "none")


if __name__ == "__main__":
    main()
