"""tpch_files.py SF OUT: TPC-H as plain Parquet files in OUT/TABLE/, written by PyArrow in the order of DuckDB's generator: Zstandard, 250,000 rows a
group, page index, all else default. lineitem has 8 files at SF 10, orders and partsupp 2, the others 1. SF needs to be a whole number."""
import glob, os, sys
import duckdb, pyarrow as pa, pyarrow.parquet as pq

SF, OUT, GROUP = int(sys.argv[1]), sys.argv[2], 250_000
ROWS = {'lineitem': 7_500_000, 'orders': 7_500_000, 'partsupp': 4_000_000}
extensions = glob.glob(sys.prefix + '/lib/python3*/site-packages/.duckdb_extensions')[0]


class Table:
    """The files of one table, begun one after the other."""
    def __init__(t, name): t.name, t.held, t.rows, t.files, t.to = name, None, 0, 0, None

    def put(t, a, last=False):
        t.held = a if t.held is None else pa.concat_tables([t.held, a])
        while t.held.num_rows >= GROUP or (last and t.held.num_rows):
            if not t.to:
                os.makedirs(f'{OUT}/{t.name}', exist_ok=True)
                t.to = pq.ParquetWriter(f'{OUT}/{t.name}/{t.name}-{t.files:03}.parquet', a.schema, compression='zstd', write_page_index=True)
            g = t.held.slice(0, GROUP); t.held = t.held.slice(GROUP); t.rows += len(g)
            t.to.write_table(g.combine_chunks(), row_group_size=GROUP)
            if t.rows % ROWS.get(t.name, 1 << 40) == 0: t.close()

    def close(t):
        if t.to: t.to.close(); t.to = None; t.files += 1


tables = {}
for step in range(SF):
    c = duckdb.connect()
    c.execute(f"set extension_directory='{extensions}'; load tpch; set memory_limit='6GB'; call dbgen(sf={SF}" + (f', children={SF}, step={step})' if SF > 1 else ')'))
    for (name,) in c.execute('select table_name from duckdb_tables()').fetchall():
        a = c.sql(f'from {name}').to_arrow_table()
        if a.num_rows: tables.setdefault(name, Table(name)).put(a)
        del a
    c.close()
for t in tables.values():
    t.put(t.held.slice(0, 0), True); t.close()
    files = glob.glob(f'{OUT}/{t.name}/*.parquet')
    print(t.name, len(files), 'files', sum(pq.read_metadata(f).num_rows for f in files), 'rows', sum(map(os.path.getsize, files)), 'bytes')
