"""range_speed.py ICEBLOOD [RANGES..]: latency of inequality joins by build side size, against DuckDB, on local files.

Joins 1 million events to 10, 100, 1,000 .. short ranges (RANGES picks the counts), alone and with an equality of 10 values
beside them, and counts overlaps between two tables of ranges, alone, with that key, and by ASOF JOIN. Best of 3 with 4 threads; a query over 20 s is given up.
Needs pyarrow, numpy and duckdb 2.0.1.
"""
import os, subprocess, sys, tempfile, time
import duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq

BIN, LIMIT = os.path.abspath(sys.argv[1]), 20
SIZES = [int(x) for x in sys.argv[2:]] or [10, 100, 1000, 10_000]
W = tempfile.mkdtemp()
g = np.random.default_rng(1)
SPAN = 1_000_000_000
pq.write_table(pa.table({'p': g.integers(0, SPAN, 1_000_000), 'g': g.integers(0, 10, 1_000_000), 'v': g.integers(0, 1000, 1_000_000)}), f'{W}/e.parquet')
for n in SIZES:
    a = g.integers(0, SPAN, n)
    pq.write_table(pa.table({'a': a, 'b': a + g.integers(1, SPAN // n * 2, n), 'g': g.integers(0, 10, n)}), f'{W}/r{n}.parquet')
db = duckdb.connect()
db.execute('SET threads = 4')


def best(run):
    out = []
    for _ in range(3):
        t = time.time()
        r = run()
        if r is None:
            return None, None
        out.append(time.time() - t)
        if out[-1] > 5:
            break
    return min(out), r


def ours(sql):
    try:
        r = subprocess.run([BIN, '--no-init', '--memory', '4000', sql], capture_output=True, text=True, timeout=LIMIT)
    except subprocess.TimeoutExpired:
        return None
    if r.returncode:
        sys.exit(r.stderr)
    return tuple(int(x) for x in r.stdout.strip().splitlines()[-1].split(','))


# Nine ranges of a week as TIMESTAMPTZ, grouped by range.
db.execute("SET timezone = 'UTC'")
db.execute(f"COPY (SELECT timestamptz '2026-01-01' + to_seconds((i * 7919) % 31536000) ts, i % 1000 v FROM range(3900000) t(i)) TO '{W}/f.parquet'")
db.execute(f"COPY (SELECT i n, timestamptz '2026-03-01' + to_days((i * 7)::INT) s, timestamptz '2026-03-01' + to_days((i * 7 + 7)::INT) e FROM range(9) t(i)) TO '{W}/w.parquet'")
WEEKS = f"SELECT count(*), sum(c * n), sum(v) FROM (SELECT r.n, count(*) c, sum(v) v FROM '{W}/f.parquet' f JOIN '{W}/w.parquet' r ON f.ts >= r.s AND f.ts < r.e GROUP BY 1)"

print(f'{"":<34}{"iceblood ms":>12}{"DuckDB ms":>11}{"rows":>12}')
bad = 0


def compare(name, sql):
    global bad
    a, x = best(lambda: ours(sql))
    b, y = best(lambda: db.execute(sql).fetchone())
    if x is not None and x != y:
        bad += 1
        print('differs', x, y)
    print(f'{name:<34}{"over " + str(LIMIT) + " s" if a is None else f"{a * 1000:.0f}":>12}{b * 1000:>11.0f}{y[0]:>12,}', flush=True)


compare('9 timestamptz ranges, 3.9M rows', WEEKS)
for n in SIZES:
    e, r = f"'{W}/e.parquet'", f"'{W}/r{n}.parquet'"
    compare(f'{n:,} ranges, point in range', f'SELECT count(*), sum(v) FROM {e} e JOIN {r} r ON e.p >= r.a AND e.p < r.b')
    compare(f'{n:,} ranges, with a key', f'SELECT count(*), sum(v) FROM {e} e JOIN {r} r ON e.g = r.g AND e.p >= r.a AND e.p < r.b')
    compare(f'{n:,} ranges, overlap', f'SELECT count(*), sum(x.g) FROM {r} x JOIN {r} y ON x.a < y.b AND y.a < x.b')
    # Both sides have as many rows, so the build side is large too with RANGES of a million and more.
    compare(f'{n:,} ranges, overlap with a key', f'SELECT count(*), sum(x.a) FROM {r} x JOIN {r} y ON x.g = y.g AND x.a < y.b AND y.a < x.b')
    compare(f'{n:,} ranges, ASOF with a key', f'SELECT count(*), sum(y.a) FROM {r} x ASOF JOIN {r} y ON x.g = y.g AND x.b >= y.a')
sys.exit(bad > 0)
