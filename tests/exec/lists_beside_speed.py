"""lists_beside_speed.py [BIN...]: quantiles, medians and lists by group beside other aggregates, 10M rows, as fractions of a second against DuckDB. All take
turns, and the best of five runs counts. Needs 1 GB on the disk."""
import re
import subprocess
import sys
import tempfile
import time

import duckdb

folder = tempfile.TemporaryDirectory()
T = f"'{folder.name}/t.parquet'"
con = duckdb.connect()
con.execute(f"""copy (select 'c' || hash(i) % 40 country, ['view', 'click', 'cart', 'buy', 'exit'][1 + (hash(i, 1) % 5)::int] event, (hash(i, 2) % 500000)::int user_id, (hash(i, 3) % 100000) / 100 price,
    'https://shop.example.com/p/' || hash(i, 4) % 200000 || '?ref=' || hash(i, 5) % 50 url from range(10000000) r(i)) to {T}""")
QUERIES = {
    'quantiles, max of text': f'select sum(q[1]), max(m) from (select country, event, max(url) m, quantile_cont(price, [0.5, 0.95]) q from {T} group by all)',
    'quantile, distinct users': f'select sum(d), count(q) from (select country, count(distinct user_id) d, approx_quantile(price, 0.9) q from {T} group by all)',
    'list, distinct users': f'select sum(d), sum(len(l)) from (select country, count(distinct user_id) d, list(price) l from {T} group by all)',
    'by user': f'select sum(q), max(e) from (select user_id, max(event) e, median(price) q from {T} group by all)',
}
for name, q in QUERIES.items():
    best = {}
    for _ in range(5):
        start = time.time()
        want = con.execute(q).fetchone()
        best['duckdb'] = min(best.get('duckdb', 1e9), time.time() - start)
        for b in sys.argv[1:]:
            r = subprocess.run([b, '--no-init', '--repeat', '2', '--mode', 'csv', q], capture_output=True, text=True)
            got = r.stdout.splitlines()[1].split(',')
            assert abs(float(got[0]) - float(want[0])) < 1e-6 * float(want[0]) and got[1] == str(want[1]), (b, q, r)
            best[b] = min(best.get(b, 1e9), int(re.findall(r'time_us=(\d+)', r.stderr)[-1]) / 1e6)
    print(f'{name:25}', '  '.join(f'{b.split("/")[-1]} {t:.3f}' for b, t in best.items()), flush=True)
