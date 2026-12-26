"""snappy.py ICEBLOOD..: ns a row on one worker to read Snappy strings and numbers, for each build given and DuckDB, in one local file.

4 million rows by PyArrow without dictionaries: urls that share parts (short literals and copies in no pattern), phrases of common words (shorter
tokens), random numbers (literals of a whole block), and rising and small numbers (copies from 8 bytes before). Medians of 7, builds in turns. Needs pyarrow, numpy and duckdb 2.0.1.
"""
import os, re, statistics, subprocess, sys, tempfile, time
import duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq

BINS = [os.path.abspath(b) for b in sys.argv[1:]] or sys.exit(__doc__)
N, W = 4_000_000, tempfile.mkdtemp()
g = np.random.default_rng(1)
hosts = [f"http://{''.join(g.choice(list('abcdefghijklmnop'), g.integers(4, 14)))}.{t}/" for t in ('com', 'ru', 'org') for _ in range(300)]
paths = [''.join(g.choice(list('abcdefghijklmnop-_/'), g.integers(5, 25))) for _ in range(5000)]
words = [''.join(g.choice(list('abcdefghijklmnop'), g.integers(3, 11))) for _ in range(3000)]
h, p, i = np.minimum(g.zipf(1.3, N) - 1, 899), np.minimum(g.zipf(1.2, N) - 1, 4999), g.integers(0, 10**7, N)
w = np.minimum(g.zipf(1.2, (N, 3)) - 1, 2999)
F = f'{W}/t.parquet'
pq.write_table(pa.table({
    'url': [f'{hosts[a]}{paths[b]}?id={c}&lang=en' if c % 3 else f'{hosts[a]}{paths[b]}' for a, b, c in zip(h, p, i)],
    'phrase': [f'{words[a]} {words[b]} {words[c]}' for a, b, c in w], 'number': g.integers(-2**62, 2**62, N),
    'rising': np.arange(N), 'small': g.integers(0, 30_000, N)}), F, compression='snappy', use_dictionary=False)
QUERIES = {'url': 'SELECT sum(strlen(url)) FROM t', 'phrase': 'SELECT sum(strlen(phrase)) FROM t', 'number': 'SELECT sum(number % 7) FROM t', 'rising': 'SELECT sum(rising % 7) FROM t',
           'small': 'SELECT sum(small % 7) FROM t'}
db = duckdb.connect()
db.execute('SET threads = 1')
print(f'{"":<10}' + ''.join(f'{os.path.basename(b)[:14]:>15}' for b in BINS) + f'{"DuckDB":>15}')
bad = 0
for name, sql in QUERIES.items():
    sql = sql.replace('FROM t', f"FROM '{F}'")
    took, answers = {b: [] for b in BINS}, set()
    for _ in range(7):
        for b in BINS:
            r = subprocess.run([b, '--no-init', '--workers', '1', '--cache-memory', '0', '--repeat', '2', sql], capture_output=True, text=True)
            if r.returncode:
                sys.exit(r.stderr)
            took[b].append(int(re.findall(r'time_us=(\d+)', r.stdout + r.stderr)[-1]) * 1000 / N)
            answers.add(r.stdout.splitlines()[1])
    theirs = []
    for _ in range(7):
        t = time.perf_counter()
        x = db.execute(sql).fetchone()[0]
        theirs.append((time.perf_counter() - t) * 1e9 / N)
    if answers != {str(x)}:
        bad += 1
        print('differs', name, answers, x)
    print(f'{name:<10}' + ''.join(f'{statistics.median(took[b]):>15.1f}' for b in BINS) + f'{statistics.median(theirs):>15.1f}', flush=True)
sys.exit(bad > 0)
