#!/usr/bin/env python3
"""row_order.py ICEBLOOD [N]: whether UPDATE and MERGE write new versions of rows in the same order every time.

N small tables (200 by default) for each statement, with 4 workers and a file for each commit, so that workers finish in any order. Prints the orders by `rowid`
that came out, and fails if a statement has more than one."""
import collections, os, re, subprocess, sys, tempfile

TABLE = "create table T(i integer, j integer); " + "".join(f"insert into T select range + {k * 100}, 1 from range(3); " for k in range(4))
STATEMENTS = {
    "UPDATE of all rows": "update T set j = 5",
    "UPDATE of some": "update T set j = 5 where i % 100 = 1",
    "UPDATE .. FROM": "update T set j = 5 from (select * from T) u where T.i = u.i",
    "MERGE": "merge into T using (select * from T) u on T.i = u.i when matched then update set j = 7",
    "DELETE": "delete from T where i % 100 = 1",
}
bad = 0
for name, sql in STATEMENTS.items():
    with tempfile.TemporaryDirectory(prefix="iceblood-order-") as d:
        os.mkdir(f"{d}/t")
        with open(f"{d}/all.sql", "w") as f:
            for k in range(int(sys.argv[2]) if len(sys.argv) > 2 else 200):
                f.write(re.sub(r"\bT\b", f"a{k}", f"{TABLE}{sql}; select 'order', string_agg(i::varchar, ' ' order by rowid) from T; drop table T;\n"))
        p = subprocess.run([sys.argv[1], "--no-init", "--folder", f"{d}/t", "--workers", "4", "--file", f"{d}/all.sql"], capture_output=True, text=True)
        if p.returncode: sys.exit(p.stderr[-1000:])
    orders = collections.Counter(line for line in p.stdout.splitlines() if line.startswith("order,"))
    bad += len(orders) != 1
    print(f"{name}: {len(orders)} order(s)", *(f"\n  {n} times {o[6:]}" for o, n in orders.most_common(4)))
sys.exit(bad > 0)
