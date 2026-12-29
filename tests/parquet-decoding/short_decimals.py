"""short_decimals.py ICEBLOOD [ICEBLOOD...] [rows=20000000]: sums over decimals of up to 8 bytes as PyArrow writes them, big-endian and of fixed length,
beside the same values in DuckDB's files (INT64), in data pages V1 and V2, with and without a filter on another column.

Prints the median ms of 8 warm runs with 4 threads, alternating between the builds given, and exits with an error when an answer differs from DuckDB's.
Needs pyarrow, numpy and duckdb 2.0.1."""
import os, re, statistics, subprocess, sys, tempfile
import duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq

BINS = [os.path.abspath(a) for a in sys.argv[1:] if '=' not in a]
ROWS = next((int(a.split('=')[1]) for a in sys.argv[1:] if a.startswith('rows=')), 20_000_000)
QUERIES = {'all rows': 'select count(*), sum(price), min(price), max(tax) from t', '2% of the rows': 'select count(*), sum(price), min(price), max(tax) from t where day between 100 and 149',
           '2%, filter on a decimal': 'select count(*), sum(price) from t where tax between 0.01 and 0.02 and day < 700'}

def main(folder):
    rng = np.random.default_rng(1)
    cents = pa.array(rng.integers(-10_000_000, 10_000_000, ROWS))
    con = duckdb.connect()
    t = pa.table({'cents': cents, 'pct': pa.array(rng.integers(0, 9, ROWS)), 'day': pa.array(rng.integers(0, 2500, ROWS).astype('int32'))})
    t = con.sql('select (cents / 100)::decimal(15, 2) price, (pct / 100)::decimal(4, 2) tax, day from t').to_arrow_table()
    files = {}
    for name, how in {'pyarrow V1 snappy': dict(data_page_version='1.0', compression='snappy'), 'pyarrow V2 zstd': dict(data_page_version='2.0', compression='zstd')}.items():
        files[name] = f'{folder}/{len(files)}.parquet'
        pq.write_table(t, files[name], use_dictionary=['tax', 'day'], **how)
    files['duckdb V1 zstd'] = f'{folder}/{len(files)}.parquet'
    con.sql(f"copy t to '{files['duckdb V1 zstd']}' (format parquet, compression zstd)")
    wrong = 0
    for file, path in files.items():
        for name, sql in QUERIES.items():
            sql = sql.replace('from t', f"from read_parquet('{path}')")
            want, times = [str(x) for x in con.execute(sql).fetchone()], {b: [] for b in BINS}
            for turn in range(4):
                for b in BINS if turn % 2 else BINS[::-1]:
                    p = subprocess.run([b, '--no-init', '--workers', '4'], input=f'{sql};' * 10, capture_output=True, text=True, check=True)
                    times[b].append(statistics.median([int(x) / 1000 for x in re.findall(r'time_us=(\d+)', p.stderr)][-8:]))
                    got = p.stdout.split('\n')[1].split(',')
                    if got != want: wrong += 1; print('WRONG', b, file, name, got, want)
            print(f'{file:18} {name:24}', '  '.join(f'{statistics.median(times[b]):7.1f}' for b in BINS), flush=True)
    return wrong

with tempfile.TemporaryDirectory() as folder: sys.exit(main(folder) > 0)
