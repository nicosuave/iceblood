"""intervals.py ICEBLOOD [N]: what passing join keys as several intervals saves, and what it costs where it can't help.

Runs each query with and without `--without key-runs` and in DuckDB, N times (9) in turn, and prints the medians of the wall
times, process start included, with the bytes and row groups read. The first queries have gaps between their keys. In the
rest one interval says as much, so both columns should be alike. Uses the tables of check.py, which has to run first, and
makes three small ones beside them. Exits with an error when answers differ.
"""
import os, re, statistics, subprocess, sys, tempfile, time
import duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq

BIN, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 9
LAKE = os.path.join(tempfile.gettempdir(), 'iceblood-tests', 'range-joins')
SMALL = os.path.join(tempfile.gettempdir(), 'iceblood-tests', 'intervals')
FIRST, DAY = 20270, 86_400_000_000


def make():
    os.makedirs(SMALL, exist_ok=True)
    g = np.random.default_rng(3)
    ts = lambda x: pa.array(x, pa.timestamp('us'))
    # An hour each, one every 36 hours: as many intervals as are kept.
    at = (np.arange(64) * 36 * 3600 * 1_000_000) + FIRST * DAY
    pq.write_table(pa.table({'x': ts(at), 'y': ts(at + 3_600_000_000)}), f'{SMALL}/hours.parquet')
    # Intervals of a second that leave no gaps to speak of, and random keys, which match nothing.
    at = np.sort(g.integers(0, 100 * DAY, 1_000_000)) + FIRST * DAY
    pq.write_table(pa.table({'x': ts(at), 'y': ts(at + 1_000_000), 'k': g.integers(0, 1 << 62, 1_000_000)}), f'{SMALL}/seconds.parquet')


ON = 's.day >= t.x AND s.day < t.y'
SUM = 'SELECT count(*), sum(v) FROM s '
QUERIES = [
    ('three days', SUM + f'JOIN t3 t ON {ON}'),
    ('200 ranges on six days, a key', SUM + f'JOIN t200 t ON s.k = t.k AND {ON}'),
    ('64 hours, 36 hours apart', SUM + 'WHERE EXISTS (SELECT 1 FROM hours t WHERE s.ts >= t.x AND s.ts < t.y)'),
    ('one range', SUM + f'JOIN t1 t ON {ON}'),
    ('one range, a key', SUM + f'JOIN t1 t ON s.k = t.k AND {ON}'),
    ('1M random keys', SUM + 'JOIN seconds t ON s.v = t.k'),
    ('1M ranges without gaps, a key', 'SELECT count(*) FROM s JOIN seconds t ON s.v = t.k AND s.ts BETWEEN t.x AND t.y'),
]


def ours(sql, more=()):
    for n in ['hours', 'seconds']:
        sql = re.sub(rf'(FROM|JOIN) {n}\b', rf"\1 '{SMALL}/{n}.parquet'", sql)
    t = time.time()
    r = subprocess.run([BIN, '--no-init', *more, '--folder', LAKE, sql], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f'{sql}\n{r.stderr}')
    return r.stdout, (time.time() - t) * 1000


def read(sql, more):
    m = re.search(r'of 100 files, ([\d,]+) of [\d,]+ row groups, [\d,]+ pages with ([\d.,]+ \w+)', ours('EXPLAIN ANALYZE ' + sql, more)[0])
    return f'{m[1]} / {m[2]}' if m else '-'


make()
db = duckdb.connect()
db.execute('SET threads = 4')
for n in ['s', 't1', 't3', 't200']:
    db.execute(f"CREATE VIEW {n} AS SELECT * FROM read_parquet('{LAKE}/{n}/data/*.parquet')")
for n in ['hours', 'seconds']:
    db.execute(f"CREATE VIEW {n} AS SELECT * FROM '{SMALL}/{n}.parquet'")
OFF = ['--without', 'key-runs']
wrong = 0
print(f'{"":<32}{"ms: intervals":>14}{"one":>8}{"DuckDB":>8}{"row groups / bytes":>22}{"one":>22}')
for name, sql in QUERIES:
    took = {'on': [], 'off': [], 'duck': []}
    for _ in range(N):
        a, ms = ours(sql)
        took['on'].append(ms)
        b, ms = ours(sql, OFF)
        took['off'].append(ms)
        t = time.time()
        rows = db.execute(sql).fetchall()
        took['duck'].append((time.time() - t) * 1000)
    theirs = ['NULL' if x is None else str(x) for x in rows[0]]
    if a != b or a.strip().splitlines()[1].split(',') != theirs:
        wrong += 1
        print(f'{name}: {a!r}, {b!r}, {theirs}')
    on, off, duck = (statistics.median(took[k]) for k in ('on', 'off', 'duck'))
    print(f'{name:<32}{on:>14.0f}{off:>8.0f}{duck:>8.0f}{read(sql, []):>22}{read(sql, OFF):>22}', flush=True)
sys.exit(wrong > 0)
