"""filters_below_speed.py [BIN...]: LATERAL queries and FULL joins over 10M rows of which WHERE keeps few, in seconds against DuckDB. All take turns, and
the best of five runs counts. Needs 300 MB on the disk."""
import re
import subprocess
import sys
import tempfile
import time

import duckdb

folder = tempfile.TemporaryDirectory()
T = f"'{folder.name}/t.parquet'"
con = duckdb.connect()
con.execute(f"""copy (select i id, timestamp '2024-01-01' + interval ((i * 0.7776)::int) second ts, (hash(i, 2) % 500000)::int user_id, ['view', 'click', 'cart', 'buy', 'exit'][1 + (hash(i, 3) % 5)::int] event,
    (hash(i, 4) % 1000)::int n from range(10000000) r(i)) to {T}""")


def side(event): return f"(select user_id, count(*) {event} from {T} where event = '{event}' group by user_id)"


QUERIES = {
    'maximum before': f'select count(p), sum(p) from (select a.id, x.p from {T} a, lateral (select max(n) p from {T} b where b.user_id = a.user_id and b.ts < a.ts) x where a.id > 9999980)',
    'sum of the user': f'select count(p), sum(p) from (select a.id, x.p from {T} a, lateral (select sum(n) p from {T} b where b.user_id = a.user_id) x where a.id > 9999980)',
    'left join': f'select count(p), sum(p + c) from (select a.id, x.* from {T} a left join lateral (select max(n) p, count(*) c from {T} b where b.user_id = a.user_id and b.ts < a.ts) x on true where a.id > 9999980)',
    'full join of rows': f"select count(*), sum(a.n) from (from {T} where event = 'view') a full join (from {T} where event = 'buy') b using (user_id) where user_id = 77",
    'full joins of totals': f'select count(*), sum(view) from {side("view")} a full join {side("buy")} b using (user_id) full join {side("cart")} c using (user_id) where user_id between 100 and 300',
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
            assert got == ['NULL' if x is None else str(x) for x in want], (b, q, r)
            best[b] = min(best.get(b, 1e9), int(re.findall(r'time_us=(\d+)', r.stderr)[-1]) / 1e6)
    print(f'{name:22}', '  '.join(f'{b.split("/")[-1]} {t:.3f}' for b, t in best.items()), flush=True)
