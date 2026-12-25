"""short_texts_speed.py BIN [OPTIONS...]: count(DISTINCT t), GROUP BY t and joins on t for texts of up to 15 bytes, in DuckDB and
with and without `id-texts` and `id-keys`.

Makes 10 million payments of 2.4 million users as Parquet in a temporary directory (about 500 MB) and runs each query seven times in one
process, so all but the first read cached pages. OPTIONS go to iceblood. Prints medians without the first run in milliseconds, and fails
where the counts differ."""
import re
import statistics
import subprocess
import sys
import tempfile
import time

import duckdb

binary, *options = sys.argv[1:]
RUNS = 7
RANGES = "join (select i w, date '2026-01-10' - 7 * (i + 1)::integer low, date '2026-01-10' - 7 * i::integer high from range(9) t(i)) on day >= low and day < high"
CASES = {
    'decimals': 'select count(distinct num) from {t}',
    'decimals, by week': "select date_trunc('week', day)::date w, count(distinct num) from {t} group by 1 order by 1",
    'decimals, nine ranges': 'select w, count(distinct num) from {t} ' + RANGES + ' group by w order by w',
    'nine ranges, beside two others': 'with a as (select w, count(distinct num) n from {t} ' + RANGES + ' group by w), b as (select w, count(*) c from {t} ' + RANGES + " where kind = 'k1' group by w), "
                                      'c as (select w, sum(i) s from {t} ' + RANGES + " where kind = 'k2' group by w) select w, n, c, s from a join b using (w) join c using (w) order by w",
    '12 bytes': 'select count(distinct name) from {t}',
    '12 bytes, by kind': 'select kind, count(distinct name) from {t} group by kind order by kind',
    'groups of decimals': 'select count(*), max(c) from (select num, count(*) c from {t} group by num)',
    'most frequent decimals': 'select num, count(*) c from {t} group by num order by c desc, num limit 10',
    'join on decimals': 'select count(*), sum(i), sum(v) from {t} join {u} using (num)',
    'semi join on decimals': 'select count(*), sum(i) from {t} where num in (select num from {u} where v % 2 = 0)',
    'groups of 12 bytes': 'select count(*), max(c) from (select name, count(*) c from {t} group by name)',
}

with tempfile.TemporaryDirectory() as d:
    con = duckdb.connect()
    for part in range(4):
        con.execute(f"""copy (select i, (hash(i, 1) % 2400000)::varchar num, 'user-' || lpad((hash(i, 1) % 2400000)::varchar, 7, '0') as name, 'k' || hash(i, 2) % 8 kind,
            timestamp '2025-10-01' + interval (i * 86400 * 101 // 10000000) second as day
            from range({part * 2_500_000}, {(part + 1) * 2_500_000}) r(i)) to '{d}/{part}.parquet' (format parquet, row_group_size 250000)""")
    con.execute(f"copy (select i::varchar num, i v from range(400000, 2400000) r(i)) to '{d}/users.parquet' (format parquet, row_group_size 250000)")
    con.execute('set parquet_metadata_cache = true')

    def ours(query, *more):
        args = [binary, '--no-init', *options, *more]
        p = subprocess.run([*args, '--repeat', str(RUNS), query], capture_output=True, text=True)
        if p.returncode: sys.exit(p.stderr[:500])
        times = [int(t) / 1000 for t in re.findall(r'time_us=(\d+)', p.stdout + p.stderr)]
        rows = subprocess.run([*args, query], capture_output=True, text=True, check=True).stdout.splitlines()[1:]
        return statistics.median(times[1:]), [r for r in rows if not r.startswith('time_us')]

    def theirs(query):
        times = []
        for _ in range(RUNS):
            start = time.perf_counter()
            rows = con.execute(query).fetchall()
            times.append((time.perf_counter() - start) * 1000)
        return statistics.median(times[1:]), [','.join(map(str, r)) for r in rows]

    for name, query in CASES.items():
        q = query.format(t=f"'{d}/[0-9].parquet'", u=f"'{d}/users.parquet'")
        (old, a), (new, b), (duck, c) = ours(q, '--without', 'id-texts,id-keys'), ours(q), theirs(q)
        if not a == b == c: sys.exit(f'{name}: {a[:3]} {b[:3]} {c[:3]}')
        print(f'{name:32} without {old:6.0f}   with {new:6.0f}   DuckDB {duck:6.0f} ms', flush=True)
