"""uuid_texts_speed.py BIN [OPTIONS...]: count(DISTINCT id) and GROUP BY id where text `id` holds UUIDs, in DuckDB and with and
without `id-texts` and `id-keys`.

Makes 12 million orders as Parquet in a temporary directory (about 1 GB) and runs each query five times in one process, so all but the first
read cached pages. OPTIONS go to iceblood. Prints medians without the first run in milliseconds, and fails where the counts differ."""
import re
import statistics
import subprocess
import sys
import tempfile
import time

import duckdb

binary, *options = sys.argv[1:]
RUNS = 5
CASES = {
    'visitors, 5 rows each, by plan': 'select plan, count(*), count(distinct visitor) from {t} group by plan order by plan',
    'visitors, 5 rows each': 'select count(distinct visitor) from {t}',
    'orders, one row each, by country': 'select country, count(*), count(distinct id), max(n) from {t} group by country order by country',
    'visitors, by 1.2M accounts': 'select sum(c), max(c), count(*) from (select account, count(distinct visitor) c from {t} group by account)',
    'rows by 2.4M visitors': 'select count(*), sum(c), sum(s) from (select visitor, count(*) c, sum(n) s from {t} group by visitor)',
    'accounts by 2.4M visitors': 'select count(*), sum(c), max(c) from (select visitor, count(distinct account) c from {t} group by visitor)',
    'orders, one row each': 'select count(distinct id) from {t}',
}

with tempfile.TemporaryDirectory() as d:
    con = duckdb.connect()
    for part in range(3):
        con.execute(f"""copy (select cast(md5('v' || hash(i, 1) % 2400000) as uuid)::varchar visitor, cast(md5('o' || i) as uuid)::varchar id,
            ['free', 'plus', 'team'][1 + (hash(i, 2) % 3)::int] plan, chr(97 + (hash(i, 3) % 20)::int) || 'x' country, i n, (hash(i, 4) % 1200000)::bigint account
            from range({part * 4_000_000}, {(part + 1) * 4_000_000}) r(i)) to '{d}/{part}.parquet' (format parquet, row_group_size 250000)""")
    con.execute('set parquet_metadata_cache = true')

    def ours(query, *more):
        args = [binary, '--no-init', *options, *more]
        p = subprocess.run([*args, '--repeat', str(RUNS), query], capture_output=True, text=True)
        if p.returncode: sys.exit(p.stderr[:500])
        times = [int(t) / 1000 for t in re.findall(r'time_us=(\d+)', p.stdout + p.stderr)]
        return statistics.median(times[1:]), subprocess.run([*args, query], capture_output=True, text=True, check=True).stdout.split()[1:]

    def theirs(query):
        times = []
        for _ in range(RUNS):
            start = time.perf_counter()
            rows = con.execute(query).fetchall()
            times.append((time.perf_counter() - start) * 1000)
        return statistics.median(times[1:]), [','.join(map(str, r)) for r in rows]

    for name, query in CASES.items():
        q = query.format(t=f"'{d}/*.parquet'")
        (old, a), (new, b), (duck, c) = ours(q, '--without', 'id-texts,id-keys'), ours(q), theirs(q)
        rows = [[x for x in r if not x.startswith('time_us')] for r in (a, b, c)]
        if not rows[0] == rows[1] == rows[2]: sys.exit(f'{name}: {rows}')
        print(f'{name:34} without {old:6.0f}   with {new:6.0f}   DuckDB {duck:6.0f} ms', flush=True)
