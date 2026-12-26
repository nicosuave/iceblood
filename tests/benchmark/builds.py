#!/usr/bin/env python3
"""Compares builds of iceblood query by query on local Parquet files, to find plans that became worse.

    builds.py LAKE QUERIES NAME=BINARY NAME=BINARY .. [--rounds N] [--only 14,78] [--workers N] [--behind 5]

LAKE has a directory or file for each table, and QUERIES a file N.sql for each query, whose table names are read there. Each run is
a new process, the builds take turns, and the medians of wall and CPU time are printed with the largest changes last. A query whose
rows differ between the builds is named too: sums of doubles may differ in the last digits. A query that a build fails is left out and named.

The last build is also compared with the fastest one of each query, as several changes can hide each other between two versions: queries that
are more than --behind percent slower are listed. The fastest median of many is a lucky one, so time those again with more rounds.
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
        rows = None
        print(f"FAILED {command[0]} {command[-1]}: {done.stderr.strip()[:200]}", flush=True)
    return wall * 1000, (after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime) * 1000, rows


def main():
    a = argparse.ArgumentParser()
    a.add_argument("lake")
    a.add_argument("queries")
    a.add_argument("builds", nargs="+", metavar="NAME=BINARY")
    a.add_argument("--rounds", type=int, default=3)
    a.add_argument("--only", default="")
    a.add_argument("--workers", default="")
    a.add_argument("--behind", type=float, default=5)
    o = a.parse_args()
    builds = [b.split("=", 1) for b in o.builds]
    names = o.only.split(",") if o.only else sorted((f[:-4] for f in os.listdir(o.queries) if f.endswith(".sql")), key=lambda n: (len(n), n))
    more = ["--workers", o.workers] if o.workers else []
    times, rows, table = {}, {}, []
    for k in range(o.rounds):
        for q in list(names):
            for name, binary in builds if k % 2 == 0 else builds[::-1]:
                wall, cpu, out = run([binary, "--no-init", "--folder", o.lake, *more, "--file", os.path.join(o.queries, f"{q}.sql")])
                times.setdefault((q, name), []).append((wall, cpu))
                rows.setdefault(q, {})[name] = out
                if out is None:
                    names.remove(q)
                    break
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
    slower = []
    for q, medians in table:
        walls = [m[0] for m in medians]
        percent = (walls[-1] / min(walls) - 1) * 100
        if percent > o.behind:
            slower.append((percent, q, walls[-1], min(walls), builds[walls.index(min(walls))][0]))
    print(f"{builds[-1][0]} more than {o.behind:g}% behind the fastest:", *(f"\n  {q:<6} {p:4.0f}%  {now:.1f} ms, {best:.1f} in {name}" for p, q, now, best, name in sorted(slower, reverse=True)))
    differ = [q for q in names if any(rows[q][name] != rows[q][first] for name, _ in builds)]
    print("other rows:", ", ".join(differ) or "none")


if __name__ == "__main__":
    main()
