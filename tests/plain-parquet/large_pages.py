"""large_pages.py ICEBLOOD [FILE...]: pages, dictionaries and row groups far past the writers' targets, against DuckDB."""
import os, random, subprocess, sys, tempfile, time
import duckdb, pyarrow as pa, pyarrow.parquet as pq

B = os.path.abspath(sys.argv[1]); only = sys.argv[2:]
D = os.path.join(os.environ.get('ICEBLOOD_TESTS') or tempfile.mkdtemp(prefix='iceblood-pages-'), 'large').replace('\\', '/')
os.makedirs(D, exist_ok=True)
random.seed(1)
refs = [random.randbytes(500).hex() for _ in range(400)]

def document(i, size):
    """JSON of about `size` bytes that repeats itself, as logs of events do."""
    event = lambda n: '{"type":"page_view","ref":"%s","n":%d}' % (random.choice(refs), n)
    return '{"id":%d,"events":[%s]}' % (i, ','.join(event(n) for n in range(size // 1040)))

TEXT = "SELECT count(*), sum(length(j)), min(j[1:40]), max(id), count(DISTINCT j) FROM '%s' WHERE j LIKE '%%]}%%'"
LIST = "SELECT count(*), sum(length(l[1])), sum(length(l[2])) FROM '%s'"
VALUES = "SELECT count(*), count(z), sum(k * 2), sum(CASE WHEN b THEN k ELSE 1 END), max(s || 'x') FROM '%s'"
files = {}

def write(name, table, query=TEXT, **options):
    if only and name not in only: return
    pq.write_table(table, f'{D}/{name}.parquet', **options)
    files[name] = query

# Arrow C++ checks a page's size every 1,024 rows, so pages and dictionaries here have 80 MB.
texts = pa.table({'id': range(1100), 'j': [document(i, 80_000) for i in range(1100)]})
for codec in ['none', 'snappy', 'gzip', 'lz4', 'zstd']:
    write(f'plain_{codec}', texts, compression=codec, use_dictionary=False, compression_level=1 if codec == 'gzip' else None)
write('plain_v2', texts, compression='zstd', use_dictionary=False, data_page_version='2.0')
write('dictionary', texts, compression='zstd')
write('delta_length', texts, compression='zstd', use_dictionary=False, column_encoding={'id': 'PLAIN', 'j': 'DELTA_LENGTH_BYTE_ARRAY'})
write('lists', pa.table({'l': [[x, x[:9]] for x in texts['j'].to_pylist()]}), LIST, compression='zstd', use_dictionary=False)
# 300 MB of strings in 20 KB.
shared = document(0, 60_000)
write('delta_shared', pa.table({'id': range(5000), 'j': [f'{shared}{i}' for i in range(5000)]}), compression='zstd', use_dictionary=False,
      column_encoding={'id': 'PLAIN', 'j': 'DELTA_BYTE_ARRAY'})
# 20 million values in one page and 80 million rows in one row group.
n = 20_000_000
many = pa.table({'k': pa.concat_arrays([pa.repeat(pa.scalar(7, pa.int64()), n // 2), pa.repeat(pa.scalar(9, pa.int64()), n // 2)]), 'z': pa.nulls(n, pa.string()),
                 'b': pa.concat_arrays([pa.repeat(False, n // 4), pa.repeat(True, n - n // 4)]), 's': pa.repeat('a', n)})
write('values', many, VALUES, row_group_size=n, max_rows_per_page=n, data_page_size=1 << 30, compression='zstd')
if not only or 'rows' in only:
    duckdb.sql(f"COPY (SELECT (i // 50000000)::BIGINT k, NULL::VARCHAR z, i < 9 b, 'a' s FROM range(80000000) t(i)) TO '{D}/rows.parquet' (ROW_GROUP_SIZE 80000000)")
    files['rows'] = VALUES
# DuckDB writes one data page for each column chunk.
if not only or 'duckdb' in only:
    duckdb.sql(f"COPY (SELECT i id, md5(i::VARCHAR) || repeat(md5((i % 50)::VARCHAR), 190) || ']}}' j FROM range(14010) t(i)) TO '{D}/duckdb.parquet' (COMPRESSION zstd)")
    files['duckdb'] = TEXT

failed = 0
for name, query in files.items():
    path = f'{D}/{name}.parquet'
    group = pq.read_metadata(path).row_group(0)
    size = max(group.column(c).total_uncompressed_size for c in range(group.num_columns))
    sql = query % path
    want = ','.join(map(str, duckdb.sql(sql).fetchall()[0]))
    start = time.time()
    r = subprocess.run([B, '--no-init', sql], capture_output=True, text=True)
    got = r.stdout.strip().split('\n')[-1].replace('""', '\0').replace('"', '').replace('\0', '"')
    ok = r.returncode == 0 and got == want
    failed += not ok
    print(f'{"ok" if ok else "FAILED"} {name}: {group.num_rows:,} rows, {size:,} bytes in a chunk, {time.time() - start:.1f} s' + ('' if ok else f'\n  got  {got[:200]} {r.stderr[-300:]}\n  want {want[:200]}'))
print(f'{len(files) - failed} of {len(files)} files read')
sys.exit(failed > 0)
