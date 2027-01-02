"""TPC-H queries with the date range that a join implies written out by hand, on tables sorted by date. See docs/research/tpch-choke-points.md.

choke_points.py ICEBLOOD FOLDER [--scale 10] [--rounds 2]   makes the tables in FOLDER if it is empty; prints the median of 7 warm runs a round, in ms
"""
import argparse
import os
import pathlib
import subprocess
import sys

import duckdb

sys.path.append(str(pathlib.Path(__file__).resolve().parents[1] / "benchmark"))
import tpch

# dbgen: l_shipdate is 1 to 121 days after o_orderdate, and l_receiptdate 1 to 30 days after l_shipdate.
IMPLIED = {
    3: ("l_orderkey = o_orderkey", "o_orderdate > date '1995-03-15' - 121 AND l_shipdate < date '1995-03-15' + 121"),
    4: ("l_orderkey = o_orderkey", "l_shipdate > date '1993-07-01' AND l_shipdate < date '1993-10-01' + 121"),
    5: ("l_orderkey = o_orderkey", "l_shipdate > date '1994-01-01' AND l_shipdate < date '1995-01-01' + 121"),
    7: ("o_orderkey = l_orderkey", "o_orderdate > date '1995-01-01' - 122 AND o_orderdate < date '1996-12-31'"),
    8: ("l_orderkey = o_orderkey", "l_shipdate > date '1995-01-01' AND l_shipdate < date '1997-01-01' + 121"),
    10: ("l_orderkey = o_orderkey", "l_shipdate > date '1993-10-01' AND l_shipdate < date '1994-01-01' + 121"),
    12: ("o_orderkey = l_orderkey", "o_orderdate > date '1994-01-01' - 152 AND o_orderdate < date '1995-01-01' AND l_shipdate >= date '1994-01-01' - 30 AND l_shipdate < date '1995-01-01'"),
}
SORTED = {"orders": "o_orderdate", "lineitem": "l_shipdate"}

p = argparse.ArgumentParser()
p.add_argument("iceblood", type=os.path.abspath)
p.add_argument("folder", type=pathlib.Path)
p.add_argument("--scale", type=float, default=10)
p.add_argument("--rounds", type=int, default=2)
a = p.parse_args()
con = duckdb.connect(config={"memory_limit": "8GB", "temp_directory": f"{a.folder}.tmp"})
con.execute("install tpch")
con.execute("load tpch")
queries = tpch.queries(con, a.scale)


def run(sql, *options):
    return subprocess.run([a.iceblood, "--no-init", "--folder", a.folder, *options, sql], capture_output=True, text=True, check=True)


if not a.folder.exists() or not any(a.folder.iterdir()):
    a.folder.mkdir(parents=True, exist_ok=True)
    con.execute(f"call dbgen(sf = {a.scale})")
    for (name,) in con.execute("select table_name from duckdb_tables()").fetchall():
        file = f"{a.folder}.{name}.parquet"
        con.execute(f"copy {name} to '{file}'")
        run(f"create table {name} as select * from read_parquet('{file}')" + (f" order by {SORTED[name]}" if name in SORTED else ""))
        os.remove(file)
con.close()


def median(sql):
    r = run(sql, "--mode", "trash", "--repeat", "10", "--without", "join-cache")
    times = sorted([int(x.split("=")[1]) for x in (r.stdout + r.stderr).splitlines() if x.startswith("time_us=")][-7:])
    return times[3] / 1000


for n, (join, implied) in IMPLIED.items():
    assert queries[n].count(join) == 1, n
    told = queries[n].replace(join, f"{join} AND {implied}")
    assert run(queries[n]).stdout == run(told).stdout, f"Q{n} differs"
    print(f"Q{n}", *[f"{median(queries[n]):.1f} -> {median(told):.1f}" for _ in range(a.rounds)], sep="  ", flush=True)
