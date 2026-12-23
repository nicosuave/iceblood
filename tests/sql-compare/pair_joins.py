"""pair_joins.py ICEBLOOD QUERIES TABLES: what joins on several keys cost over a set of queries, and how many rows they drop. A filter on
the whole tuple of keys, in the scan before such a join, could save no more than that. Goes by EXPLAIN ANALYZE."""
import glob
import re
import subprocess
import sys

every = joins = 0.0
several = []
for path in sorted(glob.glob(f"{sys.argv[2]}/*.sql")):
    text = open(path).read().split(";")[0]
    out = subprocess.run([sys.argv[1], "--no-init", "--folder", sys.argv[3], f"EXPLAIN ANALYZE {text}"], capture_output=True, text=True, check=True).stdout
    before = 0
    for line in out.split("\n"):
        m = re.match(r"   (\S.*?)\s{2,}(?:[\d,]+\s+)?([\d,]+)\s+([\d.]+) ms", line)
        if not m:
            continue
        name, rows, ms = m[1], int(m[2].replace(",", "")), float(m[3])
        every += ms
        if "join" in name and " on " in name:
            joins += ms
            if " and " in name or name.endswith("..."):
                several.append((ms, path.split("/")[-1], before, rows, name))
        before = rows
some = [x for x in several if x[3] < x[2]]
print(f"steps {every:.0f} ms over all workers, joins {joins:.0f}, those with several keys {sum(x[0] for x in several):.0f}, those of them that drop rows "
      f"{sum(x[0] for x in some):.0f}, which drop {sum(x[2] - x[3] for x in some):,} rows")
for x in sorted(some, reverse=True)[:5]:
    print(f"  {x[1]} {x[0]:.1f} ms, {x[2]:,} rows to {x[3]:,}: {x[4]}")
