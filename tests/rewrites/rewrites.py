#!/usr/bin/env python3
"""Which rewrites fire, and which steps run, for each query of TPC-H, TPC-DS, ClickBench and tests/events.

rewrites.py ICEBLOOD              fails, and names what changed, if a query doesn't run as expected/ says
rewrites.py ICEBLOOD --accept     writes the changed queries to expected/, to be committed with the change
rewrites.py ICEBLOOD OTHER        what differs between two builds, whatever expected/ says; ICEBLOOD is the older one
      --only tpcds:14,78          these queries, or a whole suite: --only events
      --show                      prints them as they are recorded

The plans depend on statistics and on rows counted during the query, so the queries run, on tables of scale factor 1.
A number of rows counts as changed when it is more than twice or less than half of the expected one.
"""
import argparse
import collections
import concurrent.futures
import difflib
import json
import os
import pathlib
import re
import subprocess
import sys

import data

EXPECTED = data.HERE / "expected"
# The steps come from a run with one worker, in which nothing depends on which worker is first. Some rewrites need two.
STEPS, REWRITES = 1, 2
# The lines of a changed query that are printed.
MOST = 40
# Lines of --stats that tell no rewrite: times, counts, and the join order, which the steps show too.
OTHER = re.compile(r"join build cache miss: |time_us|TransportStats|U rows |join order |value \d+ is |\S+: ScanStats|(scan .*|table|union of \d+|\d+ side by side|read .*): .*\b(rows read|steps|out)\b")
ROWS = re.compile(r"  = (\d+)$")


def rounded(n):
    """Two digits are enough to compare, and stay the same more often."""
    return n if n < 100 else int(float(f"{n:.1e}"))


def step(s, scans, several):
    """One line for a step: what it does without its expressions, the rows that it gives, and those that a scan read."""
    text = " ".join(s["step"].split())
    text = re.sub(r"^(filter|compute) .*", r"\1", text)
    text = re.sub(r"\b(with|of) \d+ rows", r"\1 rows", text)
    text = re.sub(r"#\d+", "#", text)
    branch = s.get("branch")
    lead = f"  {branch}: " if several and branch is not None else "  "
    if s["step"].startswith("scan ") and branch in scans:
        text += f", rows read  = {rounded(scans[branch]['rows_read'])}\n{lead}  kept"
    return f"{lead}{text}" + (f"  = {rounded(s['rows'])}" if "rows" in s else "")


def record(binary, folder, sql):
    """The lines that expected/ has for a query."""
    # A text that begins with a comment would be taken for an option.
    sql = re.sub(r"^--.*\n", "", sql, flags=re.M).strip().rstrip(";")
    run = lambda workers, *args: subprocess.run([binary, "--no-init", "--folder", str(folder), "--memory", "4096", "--workers", str(workers), *args], capture_output=True, text=True)
    told = run(REWRITES, "--stats", sql)
    ran = run(STEPS, f"explain (analyze, format json) {sql}")
    for r in (told, ran):
        if r.returncode:
            return ["failed: " + " ".join((r.stderr or r.stdout)[-300:].split())]
    fired = collections.Counter(re.sub(r"\d+", "N", x) for x in told.stderr.splitlines() if x and not OTHER.match(x))
    lines = [f"* {x}" + (f" ({n} times)" if n > 1 else "") for x, n in sorted(fired.items())]
    runs = []
    for p in json.loads(ran.stdout)["pipelines"]:
        steps = [s for s in p["steps"] if s["step"] not in ("merge", "prepare branches", "build join indexes")]
        if not steps:
            continue
        one = [re.sub(r"\d+ rows", "rows", p["what"])]
        scans = {s["branch"]: s for s in p["scans"]}
        several = len({s.get("branch") for s in steps} - {None}) > 1
        for s in steps:
            one += step(s, scans, several).split("\n")
        if runs and runs[-1][0] == one:
            runs[-1][1] += 1
        else:
            runs.append([one, 1])
    for (first, *rest), n in runs:
        lines += [first + (f" ({n} times)" if n > 1 else ""), *rest]
    return lines or ["no steps"]


def alike(old, new):
    """The same lines, but for row counts within a factor of two. Below 100 rows any count is the same."""
    if len(old) != len(new):
        return False
    for a, b in zip(old, new):
        if a == b:
            continue
        x, y = ROWS.search(a), ROWS.search(b)
        if not x or not y or ROWS.sub("", a) != ROWS.sub("", b):
            return False
        x, y = max(int(x[1]), 100), max(int(y[1]), 100)
        if x > 2 * y or y > 2 * x:
            return False
    return True


def changes(old, new):
    """The lines that differ, rewrites first. Lines whose row counts alone differ a little are left out."""
    bare = lambda lines: [ROWS.sub("", x) for x in lines]
    for tag, a, b, c, d in difflib.SequenceMatcher(None, bare(old), bare(new), autojunk=False).get_opcodes():
        if tag == "equal":
            for x, y in zip(old[a:b], new[c:d]):
                if not alike([x], [y]):
                    yield "-" + x
                    yield "+" + y
        else:
            yield from ("-" + x for x in old[a:b])
            yield from ("+" + x for x in new[c:d])


def named(lines):
    """The change in one line: the rewrites that no longer fire and those that now do, or else the steps."""
    fired = [x for x in lines if x[1] == "*"]
    told = lambda sign: "; ".join(x[1:].lstrip("* ") for x in fired or lines if x[0] == sign)[:250]
    kind = "rewrites" if fired else "steps"
    return ", ".join(f"{word} {kind}: {told(sign)}" for sign, word in (("-", "no more"), ("+", "new")) if told(sign))


def read(suite):
    path, found = EXPECTED / f"{suite}.txt", {}
    for line in path.read_text().splitlines() if path.exists() else []:
        if line.startswith("== "):
            now = found[line[3:]] = []
        else:
            now.append(line)
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("binary")
    ap.add_argument("other", nargs="?")
    ap.add_argument("--accept", action="store_true")
    ap.add_argument("--only", action="append", default=[], metavar="SUITE[:QUERY,..]")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    if a.accept and a.other:
        ap.error("--accept takes one build")
    only = {s: names.split(",") if names else None for s, _, names in (x.partition(":") for x in a.only)} or dict.fromkeys(data.SUITES)
    if not only.keys() <= set(data.SUITES):
        ap.error(f"the suites are {', '.join(data.SUITES)}")
    root = data.ensure(only)
    asked = [(s, n, q) for s in only for n, q in data.queries(s).items() if only[s] is None or n in only[s]]
    binary, other = (os.path.abspath(b) if b else None for b in (a.binary, a.other))
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        runs = [[pool.submit(record, b, root / s, q) for s, _, q in asked] for b in (binary, other) if b]
        got = [[f.result() for f in r] for r in runs]
    expected = {s: read(s) for s in only}
    was = got[0] if other else [expected[s].get(n) for s, n, _ in asked]
    changed = failed = 0
    for (s, n, _), old, new in zip(asked, was, got[-1]):
        if a.show:
            print(f"== {s} {n}", *new, sep="\n")
        if new[0].startswith("failed: "):
            print(f"BAD {s} {n} {new[0]}")
            failed += 1
            continue
        if old is not None and alike(old, new):
            continue
        changed += 1
        if not a.accept:
            lines = [] if old is None else list(changes(old, new))
            more = [f".. and {len(lines) - MOST} more lines"] if len(lines) > MOST else []
            print(f"BAD {s} {n}, " + (named(lines) if lines else f"not in {EXPECTED.name}/"), *lines[:MOST], *more, sep="\n  ")
        expected[s][n] = new
    if a.accept:
        for s in only:
            names = data.queries(s)
            (EXPECTED / f"{s}.txt").write_text("".join("\n".join([f"== {n}", *expected[s][n], ""]) for n in names if n in expected[s]))
        print(f"{changed} of {len(asked)} queries written to {EXPECTED}. Look at them: git diff {EXPECTED}")
        return 1 if failed else 0
    print(f"{len(asked)} queries, {failed} failed, {changed} run differently")
    if changed and not other:
        print("A lost rewrite is a regression. If the change is meant, or came with main, merge main, build, and commit what this writes:\n"
              "  blood build iceblood.main --release -o /tmp/iceblood && tests/rewrites/rewrites.py /tmp/iceblood --accept")
    return 1 if failed or changed and not other else 0


if __name__ == "__main__":
    sys.exit(main())
