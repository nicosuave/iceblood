"""few_groups.py NAME=BIN..: repeated queries of tables with about as many row groups as workers, from the data cache. It makes the tables: row groups
of 500,000 rows with 25 pages for each column. For 3 row groups and 2 workers, 5 and 4, 5 and 3, it prints medians of 30 runs, CPU time, and the time
that workers had nothing to do. Needs the store of tests/remote/up.sh."""
import os
import re
import statistics
import subprocess
import sys

from place import DATA

IB = f"{os.path.dirname(os.path.abspath(__file__))}/../remote/ib.sh"
ROWS = 500_000


def make(groups):
    name = f"few{groups}"
    if os.path.exists(f"{DATA}wh/{name}/metadata/version-hint.text"):
        return name
    import fx
    import numpy as np
    import pyarrow as pa
    rng = np.random.default_rng(groups)
    n = groups * ROWS
    at = pa.array(1_767_225_600_000_000 + np.sort(rng.integers(0, 86_400_000_000, n)), pa.timestamp("us"))
    names = pa.array([f"event_{x}" for x in range(200)]).take(pa.array(rng.zipf(1.5, n) % 200))
    data = pa.table({"ts": at, "name": names, "user": rng.integers(0, 200_000, n), "v": rng.integers(0, 1000, n)})
    t = fx.mk(name, data, props={"write.parquet.row-group-limit": str(ROWS), "write.parquet.page-row-limit": "20000"})
    t.append(data)
    fx.pin(t)
    return name


SQL = ("SELECT date_trunc('hour', ts), count(*), sum(v) FROM {} GROUP BY 1 ORDER BY 1",
       "SELECT name, count(*), max(ts) FROM {} WHERE v < 900 GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 5",
       "SELECT count(DISTINCT user) FROM {}")
for groups, workers in ((3, 2), (5, 4), (5, 3), (40, 4)):
    name = make(groups)
    for k, sql in enumerate(SQL):
        line, answers = f"{groups} row groups, {workers} workers, query {k + 1}:", set()
        for label, binary in (x.split("=") for x in sys.argv[1:]):
            r = subprocess.run([IB, binary, "wh", "--no-init", "--workers", str(workers), "--stats", "--repeat", "31", sql.format(name)], capture_output=True, text=True)
            if r.returncode:
                sys.exit(r.stdout + r.stderr)
            both = r.stdout + r.stderr
            ms = [int(x) / 1e3 for x in re.findall(r"time_us=(\d+)", both)][1:]
            idle = [int(x) / 1e6 for x in re.findall(r"idle_ns: (\d+)", both)]
            answers.add("".join(sorted(set(x for x in r.stdout.splitlines() if "time_us" not in x))))
            line += f"  {label} {statistics.median(ms):.1f} ms, idle {idle[-1]:.1f}"
        print(line + ("" if len(answers) == 1 else "  ANSWERS DIFFER"), flush=True)
