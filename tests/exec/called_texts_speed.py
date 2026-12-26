"""called_texts_speed.py [BIN...]: GROUP BY of texts that functions make of a long text column with few repeats, 10M rows, as fractions of a second against
DuckDB. All take turns, and the best of five runs counts. Needs 1 GB on the disk."""
import re
import subprocess
import sys
import tempfile
import time

import duckdb

folder = tempfile.TemporaryDirectory()
T = f"'{folder.name}/t.parquet'"
con = duckdb.connect()
con.execute(f"""copy (select 'https://shop.example.com/p/' || hash(i) % 200000 || '?ref=' || hash(i, 1) % 1000 || '&q=' || i url from range(10000000) r(i)) to {T}""")
QUERIES = {
    'split_part': "split_part(url, '?', 1)",
    'regexp_extract': "regexp_extract(url, 'ref=([0-9]+)', 1)",
    'upper, split_part': "upper(split_part(url, '?', 1))",
    'reverse': "reverse(split_part(url, '&', 1))",
}
for name, f in QUERIES.items():
    q = f'select n from (select {f} k, count(*) n from {T} group by k) order by n desc limit 1'
    best = {}
    for _ in range(5):
        start = time.time()
        want = con.execute(q).fetchone()[0]
        best['duckdb'] = min(best.get('duckdb', 1e9), time.time() - start)
        for b in sys.argv[1:]:
            r = subprocess.run([b, '--no-init', '--repeat', '2', '--mode', 'csv', q], capture_output=True, text=True)
            assert r.stdout.splitlines()[1] == str(want), (b, q, r)
            best[b] = min(best.get(b, 1e9), int(re.findall(r'time_us=(\d+)', r.stderr)[-1]) / 1e6)
    print(f'{name:20}', '  '.join(f'{b.split("/")[-1]} {t:.3f}' for b, t in best.items()), flush=True)
