# stacked_windows_speed.py BIN [MEMORY_MB [ROWS]]: three windows on top of each other over rows of about 600 bytes, of which they read five short columns,
# written to Parquet, against DuckDB and without narrow-windows. 3,000 MB and 3M rows by default, so that the rows don't fit. Compares the results.
import os, subprocess, sys, tempfile, time
import duckdb

BIN, MB, N = os.path.abspath(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else '3000', int(sys.argv[3]) if len(sys.argv) > 3 else 3_000_000
T = tempfile.TemporaryDirectory(prefix='iceblood-stacked-speed-')
db = duckdb.connect()
db.execute(f"set threads = 4; set memory_limit = '{MB}MB'; set temp_directory = '{T.name}/duckdb'")
db.execute(f"""copy (select i, hash(i // 12) % {N // 12} g, i // 4 % 90 d, 'tag ' || hash(i, 1) % 6 tag, 'tag ' || hash(i, 2) % 9 other,
    {', '.join(f"md5((i * {k + 3})::varchar) || md5((i + {k})::varchar) w{k}" for k in range(9))}, {', '.join(f'(hash(i, {k}) % 1000000)::int v{k}' for k in range(3, 9))}
    from range({N}) r(i)) to '{T.name}/wide.parquet'""")
QUERY = f"""with a as (select *, array_contains(array_agg(tag) over (partition by g, d), other) found from '{T.name}/wide.parquet'),
    b as (select *, array_contains(array_agg(case when found then tag end) over (partition by g, d), other) again from a)
    select *, row_number() over (partition by g order by d, again, i) n from b"""


def ours(out, *args):
    p = subprocess.run([BIN, '--no-init', '--memory', MB, '--temp', T.name, '--workers', '4', *args, f"copy ({QUERY}) to '{out}' (format parquet)"], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


for name, run in (('iceblood', lambda out: ours(out)), ('without narrow-windows', lambda out: ours(out, '--without', 'narrow-windows')),
                  ('DuckDB ' + duckdb.__version__, lambda out: db.execute(f"copy ({QUERY}) to '{out}'"))):
    out = f'{T.name}/out.parquet'
    t = time.time()
    run(out)
    took = time.time() - t
    # A sum of hashes doesn't depend on the order of the rows.
    print(f'{name}: {took:.1f} s, {os.path.getsize(out) >> 20} MB,', *db.execute(f"select count(*), sum(hash(i, found, again, n, w0, w8, v5)::hugeint) from '{out}'").fetchone(), flush=True)
    os.remove(out)
