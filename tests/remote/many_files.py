"""many_files.py NAME=BIN..: repeated queries of tables with many files, which is mostly planning. Makes both tables on first use:
50,000 files of 3 columns in 100 manifests, and 5,000 files of 100 columns in 10. Medians of 7 runs in one process, after two others,
and the first run. Counts are those of the copies that many_manifests.py lists."""
from place import DATA, HERE, TESTS
import os
import re
import statistics
import subprocess
import sys

import duckdb


def make(name, rows, columns, each, manifests, files):
    if os.path.exists(f"{DATA}{name}many"):
        return
    path = f"{TESTS}/{name}.duckdb"
    con = duckdb.connect(path)
    con.execute(f"CREATE OR REPLACE TABLE t AS SELECT i k{''.join(f', (i * {j + 3}) % {1000 + j} c{j}' for j in range(columns - 1))} FROM range({rows}) r(i)")
    con.close()
    for args in (["lakemk.py", path, name, each], ["many_manifests.py", DATA.rstrip("/"), name, "t", f"{name}many", manifests, files]):
        subprocess.run([sys.executable, f"{HERE}/{args[0]}", *map(str, args[1:])], check=True, stdout=subprocess.DEVNULL)
    os.remove(path)


make("thin", 400_000, 3, 20_000, 100, 500)
make("wide", 20_000, 100, 200, 10, 500)
for bucket in ("thinmany", "widemany", "thin"):
    for sql in ("SELECT count(*) FROM t", "SELECT sum(c1) FROM t WHERE k = 77"):
        line, answers = f"{bucket:9} {sql:36}", set()
        for name, binary in (x.split("=") for x in sys.argv[1:]):
            r = subprocess.run([f"{HERE}/ib.sh", binary, bucket, "--no-init", "--repeat", "9", sql], capture_output=True, text=True, check=True)
            ms = [int(x) / 1e3 for x in re.findall(r"time_us=(\d+)", r.stdout + r.stderr)]
            answers.add("".join(l for l in r.stdout.splitlines() if "time_us" not in l))
            line += f"  {name} {statistics.median(ms[2:]):.0f} ms, first {ms[0]:.0f}"
        print(line + ("" if len(answers) == 1 else "  ANSWERS DIFFER"), flush=True)
