"""asof_few_speed.py [BIN...]: ASOF joins of some rows of a 10M row table to 2M of its rows, in seconds against DuckDB. All take turns, and the best
of five runs counts. Needs 600 MB on the disk."""
import re
import subprocess
import sys
import tempfile
import time

import duckdb

folder = tempfile.TemporaryDirectory()
T = f"'{folder.name}/t.parquet'"
con = duckdb.connect()
con.execute(f"""copy (select i id, timestamp '2024-01-01' + interval ((hash(i, 1) % 7776000)::int) second ts, (hash(i, 2) % 500000)::int user_id, ['view', 'click', 'cart', 'buy', 'exit'][1 + (hash(i, 3) % 5)::int] event,
    (hash(i, 4) % 1000)::int n, 'https://shop.example.com/p/' || hash(i, 5) % 200000 url from range(10000000) r(i)) to {T}""")
FILTERS = {'1,000 rows': 'a.id < 1000', 'one user': 'a.user_id = 77', '1 in 1,000': 'a.n = 5', '1 in 10': 'a.n < 100', '4 in 10': 'a.n < 400', 'all': 'true'}
for name, f in FILTERS.items():
    for kind in ('', 'left '):
        q = f"select count(b.id), sum(b.id), max(b.url) from {T} a asof {kind}join (from {T} where event = 'buy') b on a.user_id = b.user_id and a.ts > b.ts where {f}"
        best = {}
        for _ in range(5):
            start = time.time()
            want = con.execute(q).fetchone()
            best['duckdb'] = min(best.get('duckdb', 1e9), time.time() - start)
            for b in sys.argv[1:]:
                r = subprocess.run([b, '--no-init', '--repeat', '2', '--mode', 'csv', q], capture_output=True, text=True)
                # Of two purchases in one second either may be the nearest.
                assert r.stdout.splitlines()[1].split(',')[0] == str(want[0]), (b, q, r)
                best[b] = min(best.get(b, 1e9), int(re.findall(r'time_us=(\d+)', r.stderr)[-1]) / 1e6)
        print(f'{kind + name:18}', '  '.join(f'{b.split("/")[-1]} {t:.3f}' for b, t in best.items()), flush=True)
