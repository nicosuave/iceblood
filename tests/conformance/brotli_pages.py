"""Parquet files with Brotli pages, written by Arrow, against the same rows without compression.

    python3 brotli_pages.py path/to/iceblood [seed] [files]

Each file has random columns (words of the static dictionary, repeats, noise, numbers, nulls, lists), sizes of pages and row
groups, page version and level. Both engines read it: iceblood has to give the rows of the uncompressed file, and DuckDB's.
"""
import os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb, pyarrow as pa, pyarrow.parquet as pq

BIN = os.path.abspath(sys.argv[1]); SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1; FILES = int(sys.argv[3]) if len(sys.argv) > 3 else 150
WORDS = 'time down life left back code data show only site city open just like free work text year over body love form book play live line help home side more word long them view find page days full head term each area from true mark able upon high date land news even next case both post used made hand here what name Link blog size base held make main user the of and in'.split()


def column(r, n):
    kind = r.randrange(7)
    if kind == 0: vals = [' '.join(r.choice(WORDS) for _ in range(r.randrange(9))) + r.choice(['', '.', '="', ' The ', '\n']) for _ in range(n)]
    elif kind == 1: vals = [r.choice('ab') * r.choice([0, 1, 5, 400]) for _ in range(n)]
    elif kind == 2: vals = [r.randbytes(r.randrange(40)) for _ in range(n)]
    elif kind == 3: vals = [r.randrange(-2**63, 2**63) for _ in range(n)]
    elif kind == 4: vals = [i // 7 for i in range(n)]
    elif kind == 5: vals = [r.random() for _ in range(n)]
    else: vals = [[r.choice(WORDS) for _ in range(r.randrange(4))] for _ in range(n)]
    if r.random() < .4: vals = [None if r.random() < .3 else v for v in vals]
    return pa.array(vals, {0: pa.string(), 1: pa.string(), 2: pa.binary(), 3: pa.int64(), 4: pa.int64(), 5: pa.float64(), 6: pa.list_(pa.string())}[kind])


def ask(path, *options):
    p = subprocess.run([BIN, '--no-init', '--mode', 'jsonlines', *options, f"select * from '{path}'"], capture_output=True, text=True, timeout=120)
    return [l for l in p.stdout.splitlines()] if p.returncode == 0 else 'error: ' + p.stderr[:300]


def one(k, folder):
    r = random.Random(SEED * 100_003 + k); n = r.choice([0, 1, 100, 5000, 40_000])
    t = pa.table({f'c{i}': column(r, n) for i in range(r.randrange(1, 5))})
    how = dict(row_group_size=r.choice([1000, 122_880]), data_page_size=r.choice([500, 20_000, 1 << 20]), data_page_version=r.choice(['1.0', '2.0']), use_dictionary=r.random() < .5)
    level = r.choice([0, 1, 4, 5, 9, 11] if n <= 5000 else [0, 1, 5])
    packed, plain = f'{folder}/{k}.br.parquet', f'{folder}/{k}.parquet'
    pq.write_table(t, packed, compression='brotli', compression_level=level, **how); pq.write_table(t, plain, compression='none', **how)
    got, want = ask(packed, '--workers', '1'), ask(plain, '--workers', '1')
    same = duckdb.connect().execute(f"select count(*) from ((from '{plain}' except all from '{packed}') union all (from '{packed}' except all from '{plain}'))").fetchone()[0] == 0
    os.remove(packed); os.remove(plain)
    return None if got == want and len(got) == n and same else f'BAD {k}: {n} rows, level {level}, {how}: {str(got)[:200]} | {str(want)[:200]}'


with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(4) as pool:
    bad = [b for b in pool.map(lambda k: one(k, folder), range(FILES)) if b]
print('\n'.join(bad[:10])); print(f'{SEED}: {FILES} files, {len(bad)} bad'); sys.exit(bool(bad))
