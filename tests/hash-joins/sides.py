"""sides.py ICEBLOOD: which input of a join is built, and the time beside DuckDB, when key values are scattered.

A fact table of 10 million rows joins a dimension of 10 thousand or 1 million rows on random 64-bit ids, as hashes and
snowflake ids are, and on dense ids. A footer bounds the distinct values of a scattered key only by the row count.
Prints the rows of each build side, peak memory and the best of five times. Exits with an error when an answer differs.
Needs pyarrow, numpy and duckdb 2.0.1.
"""
import os, re, subprocess, sys, tempfile, time
import duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq

BIN = os.path.abspath(sys.argv[1])
DIR = os.path.join(tempfile.gettempdir(), 'iceblood-tests', 'join-sides')
FACT = 10_000_000


def make():
    os.makedirs(DIR)
    g = np.random.default_rng(1)

    def scattered(x):
        return (x.astype('u8') * np.uint64(0x9E3779B97F4A7C15)).astype('i8')

    for n in (10_000, 1_000_000):
        k, d = g.integers(0, n, FACT), g.permutation(n)
        pq.write_table(pa.table({'d': k, 's': scattered(k), 'v': g.integers(0, 1000, FACT)}), f'{DIR}/fact{n}.parquet', row_group_size=1_000_000)
        pq.write_table(pa.table({'d': d, 's': scattered(d), 'w': g.integers(0, 1000, n)}), f'{DIR}/dim{n}.parquet')


def run(*args):
    r = subprocess.run([BIN, '--no-init', *args], capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr)
    return r.stdout, r.stderr


if not os.path.exists(DIR):
    make()
con = duckdb.connect()
con.execute('SET threads = 4')
bad = 0
print(f'{"rows":>9} {"join":34} {"built":>12} {"memory":>10} {"iceblood":>9} {"DuckDB":>7}  ms')
for n in (10_000, 1_000_000):
    f, d = f"'{DIR}/fact{n}.parquet' f", f"'{DIR}/dim{n}.parquet' d"
    for name, rest in [
        ('fact JOIN dim', f'{f} JOIN {d} ON f.s = d.s'),
        ('dim JOIN fact', f'{d} JOIN {f} ON f.s = d.s'),
        ('fact JOIN 10% of dim', f'{f} JOIN {d} ON f.s = d.s WHERE w < 100'),
        ('fact JOIN 90% of dim', f'{f} JOIN {d} ON f.s = d.s WHERE w < 900'),
        ('half of fact JOIN dim', f'{f} JOIN {d} ON f.s = d.s WHERE v < 500'),
        ('fact LEFT JOIN dim', f'{f} LEFT JOIN {d} ON f.s = d.s'),
        ('fact JOIN dim, dense keys', f'{f} JOIN {d} ON f.d = d.d'),
    ]:
        q = f'SELECT count(*), sum(v), sum(w) FROM {rest}'
        ours = [int(x) for x in re.findall(r'-?\d+', run(q)[0].strip().split('\n')[-1])]
        plan = run('EXPLAIN ANALYZE ' + q)[0]
        built = re.findall(r'join with (\d+) rows', plan)
        memory = re.findall(r'^memory: ([\d.]+ \wB)', plan, re.M)
        times = [int(t) / 1000 for t in re.findall(r'time_us=(\d+)', ''.join(run('--repeat', '5', q)))]
        theirs = []
        for _ in range(5):
            t = time.time()
            answer = con.execute(q).fetchall()
            theirs.append((time.time() - t) * 1000)
        same = ours == [int(x) for x in answer[0]]
        bad += not same
        print(f'{n:>9} {name:34} {"+".join(built):>12} {(memory or ["-"])[0]:>10} {min(times):9.0f} {min(theirs):7.0f}  {"" if same else f"DIFFERENT {ours} {answer}"}')
sys.exit(bad > 0)
