"""mixed_mk.py ICEBLOOD: the tables of mixed.py, in $ICEBLOOD_TESTS/mixed: a folder `lake`, the same tables with s3:// paths in
`buckets/mixed` for s3sim to serve, and their rows as Parquet for DuckDB. All tables have the same columns:

  f  120,000 rows in 8 files, with position deletes on three files and equality deletes on `id` and on `k`, null included
  g  40,000 rows in 4 files, format version 3 with deletion vectors, written by ICEBLOOD
  u  3,000 rows in 2 files, with position deletes; `id` is unique in it and in f and g
  v  59 rows,  z  none: an equality delete drops all it had

`k` and `n` join them. `k` has a few heavy keys, `n` lies far apart."""
import fastavro, glob, json, os, shutil, subprocess, sys
import duckdb, pyarrow as pa, pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.manifest import DataFile, DataFileContent, FileFormat, ManifestContent, ManifestEntry, ManifestEntryStatus, ManifestWriterV2, write_manifest_list
from pyiceberg.typedef import Record
from place import TESTS

BIN = sys.argv[1]
OUT = f'{TESTS}/mixed'
LAKE, STORE = f'{OUT}/lake', f'{OUT}/buckets/mixed'
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(LAKE)
duck = duckdb.connect()

ROWS = """select i::bigint id,
    case when hash(i, {s}, 1) % 13 = 0 then null when hash(i, {s}, 2) % 5 = 0 then hash(i, {s}, 3) % 4 else hash(i, {s}, 4) % {span} end::bigint k,
    case when hash(i, {s}, 5) % 17 = 0 then null else hash(i, {s}, 6) % 6 end::int g,
    case when hash(i, {s}, 7) % 11 = 0 then null else (hash(i, {s}, 8) % {span})::bigint * 1000003 - 900000000 end n,
    case when hash(i, {s}, 9) % 19 = 0 then null else date '2024-01-01' + (i * 200 // {rows} + hash(i, {s}, 10) % 3)::int end d,
    case when hash(i, {s}, 11) % 23 = 0 then null else timestamp '2024-01-01' + to_seconds((i * 17280000 // {rows})::bigint + (hash(i, {s}, 12) % 9000)::bigint) end ts,
    case when hash(i, {s}, 13) % 7 = 0 then null else (hash(i, {s}, 14) % 20000)::decimal(9, 2) / 100 - 40 end::decimal(9, 2) m,
    case when hash(i, {s}, 15) % 9 = 0 then null else (hash(i, {s}, 16) % 800) / 8.0 - 20 end::double x,
    case when hash(i, {s}, 17) % 10 = 0 then null when hash(i, {s}, 18) % 40 = 0 then '' else repeat(chr(97 + (hash(i, {s}, 19) % 26)::int), (hash(i, {s}, 20) % 14)::int) || (hash(i, {s}, 21) % {span}) end s,
    case when hash(i, {s}, 22) % 12 = 0 then null else ['ios', 'android', 'web', 'tv', 'Web'][1 + (hash(i, {s}, 23) % 5)::int] end p,
    case when hash(i, {s}, 24) % 15 = 0 then null else '{{"a":' || (hash(i, {s}, 25) % 50) || ',"b":{{"c":"' || ['x', 'y', 'zz'][1 + (hash(i, {s}, 26) % 3)::int] || '"}},"l":[' || (hash(i, {s}, 27) % 9) || ',2]}}' end j
    from range({rows}) r(i) order by i"""


class Deletes(ManifestWriterV2):
    def content(self): return ManifestContent.DELETES

    @property
    def _meta(self): return {**super()._meta, 'content': 'deletes'}


def delete_file(content, path, count, ids, low, high):
    f = DataFile.from_args(content=content, file_path='file://' + path, file_format=FileFormat.PARQUET, partition=Record(), record_count=count,
                           file_size_in_bytes=os.path.getsize(path), column_sizes={}, value_counts={k: count for k in low},
                           null_value_counts={}, nan_value_counts={}, lower_bounds=low, upper_bounds=high, split_offsets=None,
                           equality_ids=ids, key_metadata=None, sort_order_id=None)
    f.spec_id = 0
    return f


def add_deletes(table, deletes):
    """Puts `deletes` into the table's current snapshot, with a sequence number after those of all its files."""
    io, snap = table.io, table.current_snapshot()
    root, seq = f'{LAKE}/{table.name()[-1]}/metadata', snap.sequence_number + 1
    with Deletes(table.spec(), table.schema(), io.new_output(f'file://{root}/deletes-m0.avro'), snap.snapshot_id, 'deflate') as w:
        for d in deletes:
            w.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED, snapshot_id=snap.snapshot_id, sequence_number=None,
                                                file_sequence_number=None, data_file=d))
    manifest = w.to_manifest_file()
    with write_manifest_list(2, io.new_output(f'file://{root}/snap-deletes.avro'), snap.snapshot_id, snap.parent_snapshot_id, seq, 'deflate') as w:
        w.add_manifests([manifest] + snap.manifests(io))
    with open(table.metadata_location.replace('file://', '')) as f: meta = json.load(f)
    for x in meta['snapshots']:
        if x['snapshot-id'] == snap.snapshot_id: x['manifest-list'], x['sequence-number'] = f'file://{root}/snap-deletes.avro', seq
    meta['last-sequence-number'] = seq
    with open(f'{root}/v1.metadata.json', 'w') as f: json.dump(meta, f)
    with open(f'{root}/version-hint.text', 'w') as f: f.write('1')


def files_of(table):
    """The table's data files, in the order of their ids."""
    io = table.io
    out = [e.data_file.file_path.replace('file://', '') for m in table.current_snapshot().manifests(io) for e in m.fetch_manifest_entry(io)]
    return sorted(out, key=lambda f: pq.read_table(f, columns=['id'])['id'][0].as_py())


def position_deletes(path, gone):
    """`gone` has pairs of a file and a position, sorted."""
    schema = pa.schema([pa.field('file_path', pa.string(), False, {b'PARQUET:field_id': b'2147483546'}),
                        pa.field('pos', pa.int64(), False, {b'PARQUET:field_id': b'2147483545'})])
    pq.write_table(pa.table({'file_path': ['file://' + f for f, _ in gone], 'pos': [p for _, p in gone]}, schema=schema), path)
    return delete_file(DataFileContent.POSITION_DELETES, path, len(gone), None, {}, {})


def equality_deletes(path, field, column, values):
    schema = pa.schema([pa.field(column, pa.int64(), True, {b'PARQUET:field_id': str(field).encode()})])
    pq.write_table(pa.table({column: values}, schema=schema), path)
    return delete_file(DataFileContent.EQUALITY_DELETES, path, len(values), [field], {}, {})


def make(name, rows, files, span, seed):
    duck.execute(f"create table {name} as {ROWS.format(rows=rows, span=span, s=seed)}")
    data = duck.sql(f'from {name} order by id').to_arrow_table()
    table = catalog.create_table(f'm.{name}', data.schema, location=f'file://{LAKE}/{name}',
                                 properties={'write.parquet.row-group-limit': '6000', 'write.parquet.page-row-limit': '1000'})
    for i in range(files):
        a, b = rows * i // files, rows * (i + 1) // files
        table.append(data.slice(a, b - a))
    return table


def move(src, dst, url):
    """Copies the lake with every path in it rewritten to `url`, as remote/to_store.py does, which refuses position deletes."""
    def new(x):
        if isinstance(x, str): return x.replace(f'file://{src}/', url + '/').replace(src + '/', url + '/')
        if isinstance(x, dict): return {k: new(v) for k, v in x.items()}
        return [new(v) for v in x] if isinstance(x, list) else x
    for t in os.listdir(src):
        if not os.path.exists(f'{src}/{t}/metadata/version-hint.text'): continue
        sizes = {}
        for p in glob.glob(f'{src}/{t}/data/**/*.*', recursive=True):
            q = dst + p[len(src):]
            os.makedirs(os.path.dirname(q), exist_ok=True)
            if os.path.basename(p).startswith('position-'):
                x = pq.read_table(p)
                pq.write_table(pa.table([pa.array([new(v) for v in x['file_path'].to_pylist()]), x['pos'].combine_chunks()], schema=x.schema), q)
                sizes[url + p[len(src):]] = os.path.getsize(q)
            else: os.link(p, q)
        os.makedirs(f'{dst}/{t}/metadata', exist_ok=True)
        # Manifest lists hold the sizes of the manifests, so they come last.
        for p in sorted(glob.glob(f'{src}/{t}/metadata/*.avro'), key=lambda p: os.path.basename(p).startswith('snap-')):
            with open(p, 'rb') as f:
                r = fastavro.reader(f)
                rows, schema, meta = [new(x) for x in r], r.writer_schema, {k: v for k, v in r.metadata.items() if not k.startswith('avro.')}
            for x in rows:
                if 'manifest_length' in x: x['manifest_length'] = sizes[x['manifest_path']]
                elif x['data_file']['file_path'] in sizes: x['data_file']['file_size_in_bytes'] = sizes[x['data_file']['file_path']]
            q = dst + p[len(src):]
            with open(q, 'wb') as f: fastavro.writer(f, schema, rows, metadata=meta, codec='deflate')
            sizes[url + p[len(src):]] = os.path.getsize(q)
        with open(f'{src}/{t}/metadata/version-hint.text') as f: version = f.read().strip()
        with open(f'{src}/{t}/metadata/v{version}.metadata.json') as f, open(f'{dst}/{t}/metadata/v1.metadata.json', 'w') as g: json.dump(new(json.load(f)), g)
        with open(f'{dst}/{t}/metadata/version-hint.text', 'w') as f: f.write('1')


catalog = SqlCatalog('x', uri=f'sqlite:///{OUT}/catalog.db', warehouse=f'file://{LAKE}')
catalog.create_namespace('m')
F, U = 120_000, 3000
f, u = make('f', F, 8, 3000, 1), make('u', U, 2, 3000, 2)
add_deletes(make('v', 60, 1, 40, 3), [equality_deletes(f'{LAKE}/v/data/equality-id.parquet', 1, 'id', [7])])
add_deletes(make('z', 60, 1, 40, 4), [equality_deletes(f'{LAKE}/z/data/equality-id.parquet', 1, 'id', list(range(60)))])
duck.execute('delete from v where id = 7')
duck.execute('delete from z')

at = files_of(f)
gone = sorted((at[i], p) for i, share in ((1, 3), (4, 50), (6, 2)) for p in range(F // 8) if (p * 7919 + i) % share == 0)
ids = {p + at.index(x) * (F // 8) for x, p in gone}
position = position_deletes(f'{LAKE}/f/data/position-0.parquet', gone)
some = [i * 997 % F for i in range(900)] + [10**9]
add_deletes(f, [position, equality_deletes(f'{LAKE}/f/data/equality-id.parquet', 1, 'id', some),
                equality_deletes(f'{LAKE}/f/data/equality-k.parquet', 2, 'k', [2, 77, 1500, None, 99999])])
duck.execute('create temp table gone (id bigint)')
duck.execute('insert into gone select unnest(?)', [sorted(ids)])
duck.execute(f"delete from f where id in (from gone) or id in {tuple(some)} or k in (2, 77, 1500) or k is null")

at = files_of(u)
gone = [(at[0], p) for p in range(0, U // 2, 4)] + [(at[1], p) for p in range(700, 1100)]
add_deletes(u, [position_deletes(f'{LAKE}/u/data/position-0.parquet', sorted(gone))])
duck.execute(f"delete from u where (id < {U // 2} and id % 4 = 0) or id between {U // 2 + 700} and {U // 2 + 1099}")

duck.execute(f"create table g as {ROWS.format(rows=40_000, span=3000, s=5)}")
duck.execute(f"copy g to '{OUT}/all.parquet'")
gone = "k % 9 = 1 or id between 11000 and 12500 or (g = 3 and x > 0)"
sql = "create table g (id bigint, k bigint, g int, n bigint, d date, ts timestamp, m decimal(9, 2), x double, s varchar, p varchar, j varchar) with ('format-version' = '3');"
for i in range(4): sql += f"insert into g select * from '{OUT}/all.parquet' where id >= {i * 10_000} and id < {(i + 1) * 10_000} order by id;"
subprocess.run([BIN, '--no-init', '--folder', LAKE, sql + f'delete from g where {gone};'], check=True, stdout=subprocess.DEVNULL)
duck.execute(f'delete from g where {gone}')

for t in 'fguvz': duck.execute(f"copy (from {t} order by id) to '{OUT}/{t}.parquet'")
os.makedirs(STORE)
move(LAKE, STORE, 's3://mixed')
for t in 'fguvz':
    got = subprocess.run([BIN, '--no-init', '--folder', LAKE, f'select count(*), sum(id), count(k), sum(n), count(s) from {t}'], check=True, capture_output=True, text=True).stdout.split()[1]
    want = ','.join('NULL' if v is None else str(v) for v in duck.execute(f'select count(*), sum(id), count(k), sum(n), count(s) from {t}').fetchone())
    print(t, got, 'as expected' if got == want else f'but should be {want}')
