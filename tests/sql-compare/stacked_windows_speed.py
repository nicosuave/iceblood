# stacked_windows_speed.py BIN [MEMORY_MB [ROWS [texts]]]: three windows on top of each other over rows of about 600 bytes, of which they read five short
# columns, or with `texts` over rows of which they read long texts and the other columns repeat, written to Parquet, against DuckDB and without
# narrow-windows. 3,000 MB and 3M rows by default, so that the rows don't fit; `texts` needs 1,000 MB for that. Compares the results and says how large the files are.
import os, subprocess, sys, tempfile, time
import duckdb

BIN, MB, N = os.path.abspath(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else '3000', int(sys.argv[3]) if len(sys.argv) > 3 else 3_000_000
T = tempfile.TemporaryDirectory(prefix='iceblood-stacked-speed-')
TEXTS = sys.argv[4:] == ['texts']
db = duckdb.connect()
db.execute(f"set threads = 4; set memory_limit = '{MB}MB'; set temp_directory = '{T.name}/duckdb'")
group, tag, other, wide = f'hash(i // 12) % {N // 12}', "'tag ' || hash(i, 1) % 6", "'tag ' || hash(i, 2) % 9", 'md5((i * {0})::varchar) || md5((i + {0})::varchar)'
if TEXTS: group, tag, other, wide = 'md5((i // 40)::varchar)', "md5((i // 40 + hash(i, 1) % 9)::varchar)", "md5((i // 40 + hash(i, 2) % 9)::varchar)", "'kind ' || hash(i, {0}) % (20 * {0})"
db.execute(f"""copy (select i, {group} g, i // 4 % 90 d, {tag} tag, {other} other,
    {', '.join(f"{wide.format(k + 3)} w{k}" for k in range(9))}, {', '.join(f'(hash(i, {k}) % 1000000)::int v{k}' for k in range(3, 9))}
    from range({N}) r(i) {'order by hash(i)' if TEXTS else ''}) to '{T.name}/wide.parquet'""")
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
