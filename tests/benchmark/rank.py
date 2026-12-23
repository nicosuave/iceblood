#!/usr/bin/env python3
"""Ranks queries by how far iceblood is behind, or how thin its lead is, from what `bench run` printed.

Usage: rank.py RESULT.md [--worst 15]

A ratio is the other engine's number over iceblood's, so 2 is twice as fast (or half the bytes) and under 1 is
a loss. `typical` is the geometric mean. Only queries that both engines ran are compared, and queries with
another answer than DuckDB's own tables are listed.
"""
import argparse
import math

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("file")
ap.add_argument("--worst", type=int, default=15)
a = ap.parse_args()

lake, head, runs = "", [], {}
for line in open(a.file):
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    if line.startswith("### "):
        lake = line[4:].strip()
    elif cells[0] == "Query":
        head = cells
    elif head and cells[0][:1] == "Q" and cells[0][1:].isdigit():
        runs.setdefault(lake, {}).setdefault(cells[1], {})[cells[0]] = dict(zip(head, cells))

for lake, engines in runs.items():
    print(f"## {lake}")
    for e, rows in engines.items():
        odd = [f"{q} ({r['Answer'][:60]})" for q, r in rows.items() if r["Answer"] != "matches"]
        print(f"{e}: {len(rows) - len(odd)} of {len(rows)} answers match", *odd, sep="\n  " if odd else "")
    ours = engines["iceblood"]
    for e, rows in engines.items():
        if e == "iceblood":
            continue
        for what in ["Cold ms", "Warm ms", "Cold MB", "Cold requests"]:
            r = {q: float(rows[q][what]) / float(ours[q][what]) for q in ours
                 if q in rows and rows[q][what] not in ("", "0") and ours[q][what] not in ("", "0")}
            if not r:
                continue
            typical = math.exp(sum(map(math.log, r.values())) / len(r))
            worst = sorted(r.items(), key=lambda x: x[1])[:a.worst]
            print(f"{what} against {e}: typical {typical:.2f}, ahead on {sum(x > 1 for x in r.values())} of {len(r)}; "
                  + ", ".join(f"{q} {x:.2f}" for q, x in worst))
