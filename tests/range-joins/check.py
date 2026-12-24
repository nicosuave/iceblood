"""check.py ICEBLOOD [DIR]: what a scan reads when an inequality join with a tiny table bounds it, beside DuckDB.

Makes 10 million rows in 100 files, one a day, each of 4 row groups sorted by time, and tables of 1, 3 and 200 day
ranges. For each shape of join it compares the answers and prints the row groups each engine scanned. Exits with an
error when an answer differs. Shapes that prune less than DuckDB are printed, not failed: see docs/research/joins.md.
Needs pyiceberg, pyarrow, numpy and duckdb 2.0.1.
"""
import math, os, re, shutil, subprocess, sys, tempfile
import duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.transforms import IdentityTransform

BIN = os.path.abspath(sys.argv[1])
LAKE = os.path.abspath(sys.argv[2] if len(sys.argv) > 2 else os.path.join(tempfile.gettempdir(), 'iceblood-tests', 'range-joins'))
FIRST, DAYS, ROWS, DAY = 20270, 100, 100_000, 86_400_000_000


def make():
    os.makedirs(LAKE)
    cat = SqlCatalog('x', uri=f'sqlite:///{LAKE}/cat.db', warehouse=f'file://{LAKE}')
    cat.create_namespace('m')
    g = np.random.default_rng(1)

    def table(name, parts, by=None):
        t = cat.create_table(f'm.{name}', parts[0].schema, location=f'file://{LAKE}/{name}')
        if by:
            with t.update_spec() as u:
                u.add_field(by, IdentityTransform(), by + '_part')
        os.makedirs(f'{LAKE}/{name}/data', exist_ok=True)
        files = []
        for i, p in enumerate(parts):
            files.append(f'{LAKE}/{name}/data/{i}.parquet')
            pq.write_table(p, files[-1], compression='zstd', row_group_size=ROWS // 4, write_page_index=True, max_rows_per_page=5000)
        t.add_files(files)
        shutil.copy(cat.load_table(f'm.{name}').metadata_location.replace('file://', ''), f'{LAKE}/{name}/metadata/v1.metadata.json')
        with open(f'{LAKE}/{name}/metadata/version-hint.text', 'w') as f:
            f.write('1')

    def day(d):
        us = np.sort(g.integers(0, DAY, ROWS)) + (FIRST + d) * DAY
        return us, np.full(ROWS, FIRST + d, 'i4')

    table('s', [pa.table({
        'day': pa.array(days, pa.date32()), 'ts': pa.array(us, pa.timestamp('us')), 'tz': pa.array(us, pa.timestamp('us', 'UTC')),
        'k': g.integers(0, 1000, ROWS), 'v': g.integers(0, 1 << 40, ROWS)}) for us, days in map(day, range(DAYS))], 'day')

    def ranges(rows):
        x, y = [FIRST + a for a, _, _ in rows], [FIRST + a + n for a, n, _ in rows]
        return [pa.table({
            'id': pa.array(range(len(rows)), pa.int64()), 'k': pa.array([k for _, _, k in rows], pa.int64()),
            'x': pa.array(x, pa.date32()), 'y': pa.array(y, pa.date32()),
            'xt': pa.array([v * DAY for v in x], pa.timestamp('us')), 'yt': pa.array([v * DAY for v in y], pa.timestamp('us'))})]

    table('t1', ranges([(50, 2, 1)]))
    table('t3', ranges([(2, 1, 1), (50, 1, 2), (97, 1, 3)]))
    table('t200', ranges([(int(a), 1, int(k)) for a, k in zip(g.choice([3, 4, 5, 60, 61, 95], 200), g.integers(0, 1000, 200))]))


ON = 's.day >= t.x AND s.day < t.y'
SUM = 'SELECT count(*), sum(v) FROM '
# The shape, its query, and how many of the 400 row groups hold a matching day.
D = "WITH t AS (SELECT DATE '2025-08-22' AS d) "
E = "WITH t AS (SELECT TIMESTAMPTZ '2025-08-22 00:00:00+00' AS e) "
SHAPES = [
    ('constants', SUM + "s WHERE day >= DATE '2025-08-20' AND day < DATE '2025-08-22'", 8),
    ('dates', SUM + f's JOIN t1 t ON {ON}', 8),
    ('timestamps', SUM + 's JOIN t1 t ON s.ts >= t.xt AND s.ts < t.yt', 8),
    ('BETWEEN', SUM + 's JOIN t1 t ON s.day BETWEEN t.x AND t.y', 12),
    ('date column, timestamp bounds', SUM + 's JOIN t1 t ON s.day >= t.xt AND s.day < t.yt', 8),
    ('cast of the column', SUM + 's JOIN t1 t ON s.ts::DATE >= t.x AND s.ts::DATE < t.y', 8),
    ('timestamp column, date bounds', SUM + 's JOIN t1 t ON s.ts >= t.x AND s.ts < t.y', 8),
    ('bound plus interval', SUM + 's JOIN t1 t ON s.day >= t.x AND s.day < t.x + INTERVAL 2 DAY', 8),
    ('coalesce(bound, far date)', SUM + "s JOIN t1 t ON s.day >= t.x AND s.day < coalesce(t.y, DATE '2099-01-01')", 8),
    ('equality with an expression', SUM + 's JOIN t1 t ON s.day = t.x + 1', 4),
    ('scalar subqueries', SUM + 's WHERE day >= (SELECT min(x) FROM t1) AND day < (SELECT max(y) FROM t1)', 8),
    ('one-row CTE, date arithmetic', D + SUM + 's, t WHERE s.day >= t.d - 2 AND s.day < t.d', 8),
    ('one-row CTE, date to TIMESTAMP', D + SUM + 's, t WHERE s.ts >= t.d - 2 AND s.ts < t.d', 8),
    ('one-row CTE, text to TIMESTAMPTZ', D + SUM + "s, t WHERE s.tz >= CAST(CAST(t.d - 2 AS VARCHAR) || ' 00:00:00 UTC' AS TIMESTAMPTZ) AND s.tz < CAST(CAST(t.d AS VARCHAR) || ' 00:00:00 UTC' AS TIMESTAMPTZ)", 8),
    ('one-row CTE, TIMESTAMPTZ - INTERVAL', E + SUM + "s, t WHERE s.tz >= e - INTERVAL '2 days' AND s.tz < e", 8),
    ('CTE read twice, date arithmetic', D + "SELECT (SELECT max(d) FROM t), count(*), sum(v) FROM s, t WHERE s.day >= t.d - 2 AND s.day < t.d", 8),
    ('CTE read twice, text to TIMESTAMPTZ', D + "SELECT (SELECT max(d) FROM t), count(*), sum(v) FROM s, t WHERE s.tz >= CAST(CAST(t.d - 2 AS VARCHAR) || ' 00:00:00 UTC' AS TIMESTAMPTZ) AND s.tz < CAST(CAST(t.d AS VARCHAR) || ' 00:00:00 UTC' AS TIMESTAMPTZ)", 8),
    ('CTE read twice, minus INTERVAL', E + "SELECT (SELECT count(e) FROM t), count(*), sum(v) FROM s, t WHERE s.tz >= e - INTERVAL '2 days' AND s.tz < e", 8),
    ('LEFT JOIN ON a scalar subquery', E + SUM + "t3 r LEFT JOIN s ON s.k = r.k AND s.ts >= (SELECT e AT TIME ZONE 'UTC' FROM t) - INTERVAL '2 days'", 200),
    ('LEFT JOIN', SUM + f't1 t LEFT JOIN s ON {ON}', 8),
    ('LEFT JOIN with a key', SUM + f't1 t LEFT JOIN s ON s.k = t.k AND {ON}', 8),
    ('EXISTS over the small side', SUM + f's WHERE EXISTS (SELECT 1 FROM t1 t WHERE {ON})', 8),
    ('EXISTS over the big side', f'SELECT count(*) FROM t1 t WHERE EXISTS (SELECT 1 FROM s WHERE {ON})', 8),
    ('correlated aggregate', f'SELECT id, (SELECT sum(v) FROM s WHERE {ON}) FROM t1 t', 8),
    ('one range and a key', SUM + f's JOIN t1 t ON s.k = t.k AND {ON}', 8),
    ('three ranges', SUM + f's JOIN t3 t ON {ON}', 12),
    ('three ranges and a key', SUM + f's JOIN t3 t ON s.k = t.k AND {ON}', 12),
    ('200 ranges on six days', SUM + f's JOIN t200 t ON {ON}', 24),
    ('200 ranges on six days and a key', SUM + f's JOIN t200 t ON s.k = t.k AND {ON}', 24),
    ('three ranges, computed ends', SUM + 's JOIN t3 t ON s.ts >= t.x AND s.ts < t.x + INTERVAL 1 DAY', 12),
    ('three ranges, a cast of the column', SUM + 's JOIN t3 t ON s.ts::DATE BETWEEN t.x AND t.y - 1', 12),
    ('three days, a cast of the column', SUM + 's JOIN t3 t ON s.ts::DATE = t.x', 12),
    ('three days through a view', 'WITH w AS (SELECT ts::DATE d, v FROM s) ' + SUM + 'w JOIN t3 t ON w.d = t.x', 12),
    ('EXISTS over three ranges', SUM + f's WHERE EXISTS (SELECT 1 FROM t3 t WHERE {ON})', 12),
    ('LEFT JOIN of three ranges', SUM + f't3 t LEFT JOIN s ON {ON}', 12),
]


def cell(x):
    x = str(x)
    try:
        return float(x)
    except (TypeError, ValueError):
        return x


def ours(sql):
    r = subprocess.run([BIN, '--no-init', '--folder', LAKE, sql], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f'{sql}\n{r.stderr}')
    return r.stdout


if not os.path.exists(f'{LAKE}/t200/metadata/version-hint.text'):
    make()
db = duckdb.connect()
db.execute('SET threads = 4')
for n in ['s', 't1', 't3', 't200']:
    db.execute(f"CREATE VIEW {n} AS SELECT * FROM read_parquet('{LAKE}/{n}/data/*.parquet')")
wrong = 0
print(f'{"row groups of 400 scanned":<38}{"needed":>7}{"iceblood":>10}{"DuckDB":>8}{"MB":>9}')
for name, sql, need in SHAPES:
    mine = [[cell(x) for x in line.split(',')] for line in ours(sql).strip().splitlines()[1:]]
    theirs = [[cell(x) for x in row] for row in db.execute(sql).fetchall()]
    if len(mine) != len(theirs) or any(a != b and not math.isclose(a, b, rel_tol=1e-12) for p, q in zip(mine, theirs) for a, b in zip(p, q)):
        wrong += 1
        print(f'{name}: {mine} is not {theirs}')
    groups, mb = 0, '0 bytes'
    for line in ours('EXPLAIN ANALYZE ' + sql).splitlines():
        if m := re.search(r'of ([\d,]+) of 100 files, ([\d,]+) of [\d,]+ row groups, [\d,]+ pages with ([\d.,]+ \w+)', line):
            groups, mb = groups + int(m[2].replace(',', '')), m[3]
    plan = db.execute('EXPLAIN ANALYZE ' + sql).fetchone()[1]
    duck = sum(int(x) for x in re.findall(r'Row Groups Scanned: (\d+) / 400', plan))
    print(f'{name:<38}{need:>7}{groups:>10}{duck:>8}{mb:>12}')
sys.exit(wrong > 0)
