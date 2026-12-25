"""Every file of apache/parquet-testing, good and damaged, against DuckDB and pyarrow.

    python3 parquet_files.py path/to/iceblood

A file that iceblood reads has to have DuckDB's rows, or pyarrow's where DuckDB can't read it. One that it refuses is counted as
unsupported if UNSUPPORTED names it and says why, and as a failure if one of the others can read it. Variants have variants.py.
"""
import glob, os, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb, pyarrow.parquet as pq
import corpora
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'plain-parquet'))
from compare import duck

BIN = os.path.abspath(sys.argv[1]); ROOT = corpora.fetch('apache/parquet-testing') + '/'
UNSUPPORTED = {
    'data/float16': 'FLOAT16', 'data/floating_orders_nan_count': 'FLOAT16', 'data/byte_stream_split_extended.gzip': 'FLOAT16',
    'data/byte_array_decimal': 'decimals in BYTE_ARRAY', 'data/int32_with_uuid_logical_type': 'an annotation that does not fit its type',
    'data/map_no_value': 'maps without values', 'data/repeated_no_annotation': 'repeated fields that are not lists', 'data/repeated_primitive_no_list': 'repeated fields that are not lists',
    'data/finite_vector': 'VECTOR, a draft', 'data/encrypt': 'encryption', 'data/uniform_encryption': 'encryption', 'data/aes256': 'encryption',
    'data/int96_from_spark': 'an INT96 whose day number overflowed in Spark', 'data/nation.dict-malformed': 'a dictionary page whose size is wrong', 'data/large_string_map.brotli': 'Brotli',
}
# What differs from DuckDB on purpose, or because DuckDB is wrong.
KNOWN = {'data/nested_structs.rust.parquet': 'DuckDB shows instants inside a struct without their zone'}


def one(f):
    name = f[len(ROOT):]
    try: names, rows = corpora.ask(BIN, f"select * from '{f}'")
    except corpora.Crash as e: return 'CRASH', name, str(e)
    why = next((w for k, w in UNSUPPORTED.items() if name.startswith(k)), None)
    if names is None and why: return 'unsupported', name, why
    d = duck(duckdb.connect(), f"select * from '{f}'") if 'large_string_map' not in f else (None, '')
    try: arrow = pq.read_table(f)
    except Exception: arrow = None
    if names is None:
        if name.startswith('bad_data/') or d[0] is None and arrow is None: return 'refused, damaged', name, rows
        return 'REFUSED', name, f"{rows} | DuckDB {'can' if d[0] is not None else 'cannot'}, pyarrow {'can' if arrow is not None else 'cannot'}"
    if d[0] is not None:
        a, b = sorted(map(tuple, rows)), sorted(map(tuple, d[1]))
        if names == d[0] and a == b: return 'same as DuckDB', name, ''
        if name in KNOWN: return 'known difference', name, KNOWN[name]
        return 'WRONG', name, f'{len(a)} rows, DuckDB {len(b)}: {str([(x, y) for x, y in zip(a, b) if x != y][:1])[:400]}'
    if arrow is not None: return ('as many rows as pyarrow, DuckDB cannot read it' if arrow.num_rows == len(rows) else 'WRONG'), name, f'{len(rows)} rows, pyarrow {arrow.num_rows}'
    return 'read by iceblood alone', name, f'{len(rows)} rows'


def main():
    files = [f for f in sorted(glob.glob(ROOT + 'data/**/*.parquet*', recursive=True) + glob.glob(ROOT + 'bad_data/*.parquet')) if '/variants/' not in f]
    n = {}
    with ThreadPoolExecutor(4) as x:
        for kind, name, what in x.map(one, files):
            n[kind] = n.get(kind, 0) + 1
            if kind != 'same as DuckDB': print(f'{kind}  {name}  {what}'[:700], flush=True)
    print(f'{len(files)} files: ' + ', '.join(f'{v} {k}' for k, v in sorted(n.items())))
    sys.exit(any(k.isupper() for k in n))


main()
