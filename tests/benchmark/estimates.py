"""estimates.py BIN QUERIES (--folder TABLES | --views PARQUET) [--against BIN] [--worst N]: how far the planner's row counts are off.

Runs EXPLAIN ANALYZE on every QUERIES/*.sql and compares the rows that each join was expected to give when it began with those it gave. The error is the
larger of the two over the smaller, each plus one (the q-error of Moerkotte et al., VLDB 2009). TABLES is what `--folder` of iceblood takes, PARQUET a
directory with NAME.parquet per table. An order is settled again after each build side, so a wrong count matters only if it changes what runs next:
compare times as well."""
import argparse
import glob
import math
import os
import re
import subprocess
import sys

sys.path.pop(0)  # concurrent.py beside this script hides the module.
from concurrent.futures import ThreadPoolExecutor

STEP = re.compile(r"   (\S.*?)\s{2,}([\d,]+)\s+([\d,]+)\s+[\d,.]+ ms")
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("bin")
ap.add_argument("queries")
ap.add_argument("--folder")
ap.add_argument("--views")
ap.add_argument("--against")
ap.add_argument("--worst", type=int, default=20)
a = ap.parse_args()
if not a.folder and not a.views:
    ap.error("one of --folder and --views is needed")
tables = {os.path.basename(f)[:-8]: os.path.abspath(f) for f in glob.glob(f"{a.views}/*.parquet")} if a.views else {}


def number(text):
    return int(text.replace(",", ""))


def joins(path, file):
    with open(file) as f:
        query = f.read().strip().rstrip(";")
    if a.views:  # The Join Order Benchmark has a table named `at`, a word of SQL.
        query = re.sub(r"\bat\b(?=\.|,|\s*$)", '"at"', query, flags=re.M)
    views = "".join(f"create or replace temp view {t} as from read_parquet('{p}');\n" for t, p in tables.items() if re.search(rf"\b{t}\b", query))
    where = ["--folder", a.folder] if a.folder else []
    p = subprocess.run([path, "--no-init", *where, "--workers", "2"], input=f"{views}explain analyze {query};\n", capture_output=True, text=True, timeout=300)
    steps = [m for m in map(STEP.match, p.stdout.splitlines()) if m]
    if p.returncode or not steps:
        return None, (p.stderr or p.stdout).strip()[-300:]
    return [(m[1], number(m[2]), number(m[3])) for m in steps if " join " in m[1]], ""


def off(step):
    return max((step[1] + 1) / (step[2] + 1), (step[2] + 1) / (step[1] + 1))


files = sorted(glob.glob(f"{a.queries}/*.sql"))
failed = not files
for path in [p for p in (a.against, a.bin) if p]:
    with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:
        results = list(pool.map(lambda f: joins(path, f), files))
    found = []
    for file, (steps, error) in zip(files, results):
        if steps is None:
            print(f"FAIL {file}: {error}")
            failed = True
        found += [(off(s), os.path.basename(file)[:-4], s) for s in steps or []]
    found.sort(key=lambda x: x[0])
    if not found:
        continue
    at = lambda share: found[min(int(len(found) * share), len(found) - 1)][0]
    mean = math.exp(sum(math.log(x[0]) for x in found) / len(found))
    print(f"{path}: {len(found)} joins, geometric mean {mean:.2f}, median {at(0.5):.1f}, p90 {at(0.9):.1f}, over 10x {sum(x[0] > 10 for x in found)}, over 100x {sum(x[0] > 100 for x in found)}")
if a.worst and found:
    for error, name, (what, expected, real) in reversed(found[-a.worst:]):
        print(f"{error:8.0f}x {name:5} expected {expected}, got {real}: {what[:110]}")
sys.exit(failed)
