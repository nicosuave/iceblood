"""word_joins_speed.py [BIN...]: joins of 2.5M by 1.25M of 10M events on short texts and on UUIDs, stored as text or not, grouping by them above the join
or by them and another key of the table, and casts between the two, as fractions of a second against DuckDB. All take turns, and the best of five runs counts. Needs 2 GB on the disk."""
import re
import subprocess
import sys
import tempfile
import time

import duckdb

folder = tempfile.TemporaryDirectory()
T = f"'{folder.name}/t.parquet'"
con = duckdb.connect()
con.execute(f"""copy (select i, ['view', 'view', 'view', 'view', 'cart', 'cart', 'buy', 'buy', 'buy', 'other'][1 + (hash(i) % 10)::int] event, 'c' || hash(i, 1) % 20 country,
    'session-' || (i // 100000 * 5000 + hash(i, 2) % 25000) || '-' || hash(i, 3) % 4 "session", md5("session")::uuid u, u::varchar id,
    (hash(i, 4) % 500000)::integer user_id from range(10000000) r(i))
    to {T} (format parquet)""")
SIDES = f"(from {T} where event = 'buy') a join (from {T} where event = 'view') b on "
QUERIES = {
    'session': f'select count(*) from {SIDES} a.session = b.session',
    'session, country': f'select count(*) from {SIDES} a.session = b.session and a.country = b.country',
    'UUID as text': f'select count(*) from {SIDES} a.id = b.id',
    'UUID': f'select count(*) from {SIDES} a.u = b.u',
    'by session': f'select max(n) from (select a.session, count(*) n from {SIDES} a.session = b.session group by a.session)',
    'by UUID': f'select max(n) from (select a.u, count(*) n from {SIDES} a.u = b.u group by a.u)',
    'max of UUID as text': f'select max(a.id) from {SIDES} a.id = b.id',
    'distinct sessions': f'select count(distinct a.session) from {SIDES} a.session = b.session',
    'top session, event': f'select n from (select session, event, count(*) n from {T} group by all) order by n desc, session, event limit 1',
    'top session, user': f'select n from (select session, user_id, count(*) n from {T} group by all) order by n desc, session limit 1',
    'last by session': f'select n from (select session, country, max(i) n from {T} group by all) order by n desc limit 1',
    'event of session': f'select sum(n) from (select event, count(*) n from (select distinct session, event from {T}) group by event)',
    'text to UUID': f'select max(id::uuid) from {T}',
    'UUID to text': f'select max(u::varchar) from {T}',
}
for name, q in QUERIES.items():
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
