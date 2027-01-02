"""A copy of TPC-H tables with the same number of files and the rows in random order, for gate.py --shuffled.

    python3 shuffle.py --binary PATH --parquet DIR --out DIR [--memory 5]

DIR has one TABLE.parquet for each table, as DuckDB's tpch extension and COPY make them. Needs the duckdb package.
"""
import argparse, os, shutil, subprocess, sys
import duckdb

ap = argparse.ArgumentParser()
ap.add_argument('--binary', required=True); ap.add_argument('--parquet', required=True); ap.add_argument('--out', required=True)
ap.add_argument('--memory', type=int, default=5, help='gigabytes')
a = ap.parse_args()
FILES = {'lineitem': (18, 'l_orderkey * 8 + l_linenumber'), 'orders': (12, 'o_orderkey'), 'customer': (6, 'c_custkey'), 'part': (6, 'p_partkey'),
         'partsupp': (6, 'ps_partkey * 7 + ps_suppkey'), 'supplier': (6, 's_suppkey'), 'nation': (1, ''), 'region': (1, '')}
if os.path.exists(a.out): sys.exit(f'{a.out} exists')
os.makedirs(a.out)
part = f'{a.out}.part.parquet'
c = duckdb.connect(); c.execute(f"SET memory_limit = '{a.memory}GB'; SET temp_directory = '{a.out}.tmp'")


def iceblood(sql):
    r = subprocess.run([a.binary, '--no-init', '--folder', a.out, '--memory', str(a.memory * 1000), sql], capture_output=True, text=True)
    if r.returncode: sys.exit(r.stderr[-600:])


for t, (files, key) in FILES.items():
    for i in range(files):
        # One hash picks the file and another the place in it.
        rows = f'WHERE hash({key}, 7) % {files} = {i} ORDER BY hash({key}, 11)' if key else ''
        c.execute(f"COPY (SELECT * FROM '{a.parquet}/{t}.parquet' {rows}) TO '{part}'")
        if i == 0: iceblood(f"CREATE TABLE {t} AS SELECT * FROM read_parquet('{part}') LIMIT 0")
        iceblood(f"INSERT INTO {t} SELECT * FROM read_parquet('{part}')")
        os.remove(part)
    print(t, flush=True)
shutil.rmtree(f'{a.out}.tmp', ignore_errors=True)
