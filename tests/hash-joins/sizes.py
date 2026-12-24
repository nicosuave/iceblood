"""sizes.py ICEBLOOD [ROWS..]: hash joins of 10 million rows with builds of ROWS rows, beside DuckDB, on local files.

Keys are dense, scattered (hashed, so no bitmap or range can stand for them), text, or a pair; all or a tenth of the rows
have a match, and joins are inner, left, anti or null-safe. Prints ms, best of 4 warm runs in one process, 4 threads.
Needs pyarrow, numpy and duckdb 2.0.1.
"""
import os, re, subprocess, sys, tempfile, time
import duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq

BIN = os.path.abspath(sys.argv[1])
SIZES = [int(x) for x in sys.argv[2:]] or [10_000, 100_000, 1_000_000, 5_000_000]
W, P = tempfile.mkdtemp(), 10_000_000
g = np.random.default_rng(1)


def scatter(x):
    return (x.astype('u8') * np.uint64(0x9E3779B97F4A7C15)).astype('i8')



db = duckdb.connect()
db.execute('SET threads = 4')
print(f'{"build rows, keys, join":<44}{"rows out":>12}{"iceblood":>10}{"DuckDB":>8}')
bad = 0
for n in SIZES:
    for share in [1.0, 0.1]:
        k = g.integers(0, int(n / share), P)
        pq.write_table(pa.table({'d': k, 's': scatter(k), 'x': (k // 1000).astype('i4'), 'y': (k % 1000).astype('i4'), 'v': g.integers(0, 1000, P)}), f'{W}/p.parquet', row_group_size=1_000_000)
        b = g.permutation(n)
        pq.write_table(pa.table({'d': b, 's': scatter(b), 'x': (b // 1000).astype('i4'), 'y': (b % 1000).astype('i4'), 'w': g.integers(0, 1000, n)}), f'{W}/b.parquet')
        p, q = f"'{W}/p.parquet' p", f"'{W}/b.parquet' b"
        cases = [('dense', f'SELECT count(*), sum(v + w) FROM {p} JOIN {q} ON p.d = b.d'),
                 ('scattered', f'SELECT count(*), sum(v + w) FROM {p} JOIN {q} ON p.s = b.s'),
                 ('pair', f'SELECT count(*), sum(v + w) FROM {p} JOIN {q} ON p.x = b.x AND p.y = b.y')]
        if share < 1:
            cases += [('scattered, LEFT', f'SELECT count(*), sum(v + coalesce(w, 0)) FROM {p} LEFT JOIN {q} ON p.s = b.s'),
                      ('scattered, ANTI', f'SELECT count(*), sum(v) FROM {p} WHERE NOT EXISTS (SELECT 1 FROM {q} WHERE p.s = b.s)'),
                      ('scattered, IS NOT DISTINCT FROM', f'SELECT count(*), sum(v + w) FROM {p} JOIN {q} ON p.s IS NOT DISTINCT FROM b.s')]
        for name, sql in cases:
            r = subprocess.run([BIN, '--no-init', '--repeat', '4', sql], capture_output=True, text=True)
            if r.returncode:
                sys.exit(r.stderr)
            mine = min(int(x) for x in re.findall(r'time_us=(\d+)', r.stdout + r.stderr)) / 1000
            answer = next(l for l in r.stdout.splitlines() if re.fullmatch(r'\d+,\d+', l))
            took = []
            for _ in range(4):
                t = time.time()
                want = db.execute(sql).fetchone()
                took.append((time.time() - t) * 1000)
            if answer != f'{want[0]},{want[1]}':
                bad += 1
                print('differs', answer, want)
            print(f'{f"{n:,}, {name}, {share:.0%} match":<44}{want[0]:>12,}{mine:>10.0f}{min(took):>8.0f}', flush=True)
sys.exit(bad > 0)
