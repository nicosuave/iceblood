"""delete_files.py NAME=BIN..: DELETE of half of 10 million rows in 40 files, by partition, by the bounds of a column, and with one file
in part. The table is made anew before each. Medians of 5 runs, the most memory used, and what was asked of the store."""
from place import DATA, HERE
import json
import os
import shutil
import statistics
import subprocess
import sys
import urllib.request

SIM = "http://127.0.0.1:9110/_sim/"
MAKE = "CREATE TABLE erased PARTITIONED BY (d) AS SELECT (i // 250000)::INT d, i k, (hash(i) % 1000000)::BIGINT v FROM range(10000000) t(i)"
web = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def run(binary, sql):
    """The answer, milliseconds, and the memory in MB."""
    p = subprocess.Popen([f"{HERE}/ib.sh", binary, "erase", "--no-init", sql], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines = p.stdout.read().split()
    _, status, used = os.wait4(p.pid, 0)
    if status:
        sys.exit(" ".join(lines))
    return lines[1], int(lines[-1].split("=")[1]) / 1e3, used.ru_maxrss / 1024


for where in ("d < 20", "k < 5000000", "k < 5100000"):
    for name, binary in (x.split("=") for x in sys.argv[1:]):
        runs = []
        for _ in range(5):
            shutil.rmtree(f"{DATA}erase", ignore_errors=True)
            os.makedirs(f"{DATA}erase")
            run(binary, MAKE)
            web.open(urllib.request.Request(SIM + "reset", method="POST")).read()
            runs.append(run(binary, f"DELETE FROM erased WHERE {where}"))
            seen = json.load(web.open(SIM + "stats"))
        print(f"{where:12} {name:8} {runs[0][0]} rows  {statistics.median(r[1] for r in runs):5.0f} ms  {max(r[2] for r in runs):4.0f} MB  "
              f"{seen['gets']} reads of {seen['bytes'] / 1e6:.2f} MB, {seen['writes']} writes", flush=True)
shutil.rmtree(f"{DATA}erase", ignore_errors=True)
