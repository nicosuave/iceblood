"""fan_out.py NAME=BIN..: a join that makes 29 rows of each of 2 million, read from 3 row groups with 4 workers, so that how the rows are shared out decides
the time. It prints medians of the first run of 5 processes and of 5 repeats, and the time that workers had nothing to do. It makes the tables. Needs the
store of tests/remote/up.sh."""
import os
import re
import statistics
import subprocess
import sys

from place import DATA

IB = f"{os.path.dirname(os.path.abspath(__file__))}/../remote/ib.sh"
KEYS, EACH, ROWS, GROUPS = 40_000, 29, 2_000_000, 3


def make():
    if os.path.exists(f"{DATA}wh/fan_many/metadata/version-hint.text"):
        return
    import fx
    import numpy as np
    import pyarrow as pa
    rng = np.random.default_rng(7)
    few = pa.table({"k": rng.integers(0, KEYS, ROWS), "w": rng.integers(0, 1000, ROWS), "day": rng.integers(0, 365, ROWS)})
    many = pa.table({"k": rng.permutation(np.repeat(np.arange(KEYS), EACH)), "v": rng.integers(0, 1000, KEYS * EACH)})
    for name, data, group in ("fan_few", few, ROWS // GROUPS + 1), ("fan_many", many, 200_000):
        t = fx.mk(name, data, props={"write.parquet.row-group-limit": str(group), "write.parquet.page-row-limit": "20000"})
        t.append(data)
        fx.pin(t)


make()
JOIN = "FROM fan_few f JOIN fan_many m ON f.k = m.k"
for label_sql, sql in (("all rows", f"SELECT f.day, count(*), sum(f.w * m.v), max(m.v - f.w) {JOIN} GROUP BY 1 ORDER BY 1"),
                       ("filtered", f"SELECT f.day, count(*), sum(f.w * m.v) {JOIN} WHERE f.w < 300 GROUP BY 1 ORDER BY 1")):
    for workers in (4, 64):
        line, answers = f"{label_sql}, {workers} workers:", set()
        for label, binary in (x.split("=") for x in sys.argv[1:]):
            first, later, idle = [], [], []
            for repeat in (1, 1, 1, 1, 6):
                r = subprocess.run([IB, binary, "wh", "--no-init", "--workers", str(workers), "--stats", "--repeat", str(repeat), sql], capture_output=True, text=True, env=os.environ | {"CORES": "0-3"})
                both = r.stdout + r.stderr
                if r.returncode:
                    sys.exit(both)
                ms = [int(x) / 1e3 for x in re.findall(r"time_us=(\d+)", both)]
                first.append(ms[0])
                later += ms[1:]
                idle.append(max(int(x) / 1e6 for x in re.findall(r"idle_ns: (\d+)", both)))
                answers.add("".join(sorted(set(x for x in r.stdout.splitlines() if "time_us" not in x))))
            line += f"  {label} first {statistics.median(first):.0f} ms, idle {statistics.median(idle):.0f}, later {statistics.median(later):.0f};"
        print(line + ("" if len(answers) == 1 else "  ANSWERS DIFFER"), flush=True)
