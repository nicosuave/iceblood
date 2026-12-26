"""rare_rows_speed.py [BIN...]: totals by user of 10M rows, joined to the users with an amount in a range, in seconds against DuckDB. All take turns,
and the best of five runs counts. Needs 300 MB on the disk."""
import re
import subprocess
import sys
import tempfile
import time

import duckdb

folder = tempfile.TemporaryDirectory()
T = f"'{folder.name}/t.parquet'"
con = duckdb.connect()
con.execute(f"""copy (select (hash(i, 2) % 500000)::int user_id, ((hash(i, 3) % 100000) / 100)::double price, (hash(i, 4) % 1000)::int n from range(10000000) r(i)) to {T}""")
TOTALS = f'(select user_id, sum(n) s from {T} group by user_id) a'
FILTERS = {'1 in 10,000': 'price > 999.9', '1 in 100': 'price < 10', '1 in 10': 'price > 900', '7 in 10': 'price > 300', 'twice the amount': 'price * 2 > 1999.8', 'none': 'price + 1 < 0'}
QUERIES = {}
for name, f in FILTERS.items():
    QUERIES[f'IN, {name}'] = f'select count(*), sum(s) from {TOTALS} where user_id in (select user_id from {T} where {f})'
    QUERIES[f'join, {name}'] = f'select count(*), sum(s) from {TOTALS} join {T} b using (user_id) where {f}'
for name, q in QUERIES.items():
    best = {}
    for _ in range(5):
        start = time.time()
        want = con.execute(q).fetchone()
        best['duckdb'] = min(best.get('duckdb', 1e9), time.time() - start)
        for b in sys.argv[1:]:
            r = subprocess.run([b, '--no-init', '--repeat', '2', '--mode', 'csv', q], capture_output=True, text=True)
            got = r.stdout.splitlines()[1].split(',')
            assert got == ['NULL' if x is None else str(x) for x in want], (b, q, r)
            best[b] = min(best.get(b, 1e9), int(re.findall(r'time_us=(\d+)', r.stderr)[-1]) / 1e6)
    print(f'{name:25}', '  '.join(f'{b.split("/")[-1]} {t:.3f}' for b, t in best.items()), flush=True)
