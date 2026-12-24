"""wide_footers.py DIR BUILD.. [--columns 300] [--groups 200] [--files 8] [--rounds 9]: times queries on a wide table
whose files have many row groups, so that footers are most of the work. Makes the table in DIR if it isn't there.

Each round runs every build once per query, in turn, with `--cold`. Prints the median query time, without startup, and
fails if the builds' answers differ."""
import argparse
import os
import re
import statistics
import subprocess

p = argparse.ArgumentParser()
p.add_argument('dir')
p.add_argument('builds', nargs='+')
p.add_argument('--columns', type=int, default=300)
p.add_argument('--groups', type=int, default=200)
p.add_argument('--files', type=int, default=8)
p.add_argument('--rounds', type=int, default=9)
p.add_argument('--workers', type=int, default=4)
a = p.parse_args()
root = os.path.abspath(a.dir)

if not os.path.isdir(f'{root}/wide'):
    import duckdb
    from pyiceberg.catalog.sql import SqlCatalog
    os.makedirs(root, exist_ok=True)
    kinds = ['(i * {k} + {f}) % 100003', '(i * {k} % 1000) / 8.0', "'v' || (i * {k} % 5000)"]
    cols = ', '.join(f'{kinds[k % 3]} AS c{k}'.replace('{k}', str(k + 1)) for k in range(a.columns))
    con = duckdb.connect()
    for f in range(a.files):
        n = a.groups * 2048
        con.sql(f"COPY (SELECT i AS id, {cols.replace('{f}', str(f))} FROM range({f * n}, {(f + 1) * n}) r(i)) TO '{root}/f{f}.parquet' (ROW_GROUP_SIZE 2048, COMPRESSION zstd)")
    files = [f'{root}/f{f}.parquet' for f in range(a.files)]
    cat = SqlCatalog('x', uri=f'sqlite:///{root}/cat.db', warehouse=f'file://{root}')
    cat.create_namespace('m')
    import pyarrow.parquet
    t = cat.create_table('m.wide', schema=pyarrow.parquet.read_schema(files[0]), location=f'file://{root}/wide')
    t.add_files(files)

n = a.files * a.groups * 2048
QUERIES = [
    f'SELECT count(*), sum(c0) FROM wide WHERE id BETWEEN {n // 3} AND {n // 3 + 1000}',
    'SELECT sum(c3) FROM wide',
    'SELECT c2, count(*), avg(c4) FROM wide WHERE c0 < 500 GROUP BY c2 ORDER BY 2 DESC, 1 LIMIT 5',
]
UNIT = {'us': 0.001, 'µs': 0.001, 'ms': 1, 's': 1000}


def run(build, sql):
    r = subprocess.run([build, '--no-init', '--folder', root, '--workers', str(a.workers), '--cold', '--profile', sql], capture_output=True, text=True)
    if r.returncode: raise SystemExit(f'{build}: {r.stderr}')
    took = re.search(r'([\d.,]+) (us|µs|ms|s)\s*$', r.stderr.splitlines()[0])
    return r.stdout, float(took[1].replace(',', '')) * UNIT[took[2]]


for sql in QUERIES:
    times = {b: [] for b in a.builds}
    said = set()
    for r in range(a.rounds):
        for b in a.builds if r % 2 else a.builds[::-1]:
            out, ms = run(b, sql)
            said.add(out)
            times[b].append(ms)
    if len(said) > 1: raise SystemExit(f'the builds disagree on {sql}: {said}')
    print('  '.join(f'{statistics.median(times[b]):8.1f} ms' for b in a.builds), sql, flush=True)
