"""file_views.py BINARY [-v]: read_text, read_blob, parquet_schema, parquet_metadata, parquet_file_metadata and parquet_kv_metadata against
DuckDB, over files of DuckDB and of pyarrow. `-v` lists the columns that iceblood lacks."""
import csv, datetime, decimal, io, os, subprocess, sys, tempfile, duckdb

BIN, D = sys.argv[1], tempfile.mkdtemp().replace('\\', '/')
con = duckdb.connect(); con.execute("set timezone = 'UTC'")
con.execute(f"""copy (select 1::tinyint ti, -2::smallint si, 3::integer i, -4::bigint b, 5::hugeint h, 200::utinyint u1, 60000::usmallint u2, 4000000000::uinteger u4,
    18446744073709551615::ubigint u8, 1.5::float f, 0.1::float f2, -2.25::double d, 1e300::double d2, 12.34::decimal(4, 2) d4, -0.045::decimal(12, 3) d12, -1.2::decimal(30, 1) d30, 'é' s, 'x\\xAA'::blob bl, true bo,
    date '1924-02-03' dt, time '10:11:12.5' tm, timestamp '2024-02-03 04:05:06.7' ts, timestamptz '2024-02-03 04:05:06+00' tz, '2024-02-03 04:05:06'::timestamp_ns tn, '2024-02-03 04:05:06'::timestamp_ms tms,
    interval 3 days iv, uuid '00112233-4455-6677-8899-aabbccddeeff' u, [1, 2] l, {{'a': 1, 'B c': 'q'}} st, map {{'k': 1}} m, '{{"a":1}}'::json j, null::int n, [{{'x': [1]}}] ls, map {{'k': {{'z': 1}}}} ms)
    to '{D}/a.parquet' (kv_metadata {{origin: 'here', n: 7}}, field_ids 'auto')""")
con.execute(f"copy (select range i, range % 7 k, case when range % 3 = 0 then 'v' || range end s, range / 3 q from range(30000)) to '{D}/b.parquet' (row_group_size 10000, compression zstd)")
con.execute(f"copy (select 1 a where false) to '{D}/none.parquet'")
files = ['a', 'b', 'none']
try:
    import pyarrow as pa, pyarrow.parquet as pq
    t = pa.table({'i': pa.array([1, None, 3], pa.int32()), 'u': pa.array([1, 2, 2 ** 32 - 1], pa.uint32()), 's': ['a', None, 'c'], 'd': pa.array([decimal.Decimal('1.10'), None, decimal.Decimal('-3.25')], pa.decimal128(20, 2)),
        't': pa.array([datetime.datetime(2024, 1, 2, 3, 4, 5)] * 3, pa.timestamp('ms', 'UTC')), 'n': pa.array([datetime.datetime(2024, 1, 2)] * 3, pa.timestamp('ns')), 'c': pa.array([datetime.time(1, 2, 3)] * 3, pa.time32('ms')),
        'l': pa.array([[1], [], None], pa.list_(pa.int64())), 'm': pa.array([[('a', 1)], [], None], pa.map_(pa.string(), pa.int32())), 'r': pa.array([{'x': 1.5}] * 3), 'b': [True, False, None], 'z': pa.nulls(3), 'h': pa.array([1.5, 2, 3], pa.float16())})
    for name, more in {'p1': {}, 'p2': {'version': '1.0', 'compression': 'gzip'}, 'p3': {'use_dictionary': False, 'write_page_index': True, 'compression': 'none', 'use_deprecated_int96_timestamps': True}}.items():
        pq.write_table(t, f'{D}/{name}.parquet', row_group_size=2, **more); files.append(name)
except ImportError: print('pyarrow is missing: its files are left out')
open(f'{D}/t.txt', 'wb').write("it's\n\ttext, \"é\"\r\n".encode()); open(f'{D}/u.txt', 'wb').write(b''); open(f'{D}/x.bin', 'wb').write(bytes(range(256)))
SAME = [f"{f}('{D}/{n}.parquet')" for f in ('parquet_schema', 'parquet_metadata', 'parquet_file_metadata', 'parquet_kv_metadata') for n in files] + [
    f"parquet_schema('{D}/*.parquet')", f"parquet_metadata(['{D}/a.parquet', '{D}/b.parquet'])", f"read_text('{D}/*.txt')", f"read_text(['{D}/t.txt', '{D}/t.txt'])", f"read_blob('{D}/x.bin')", f"read_blob('{D}/*.txt')", f"read_text('{D}/no*.txt')", f"parquet_schema('{D}/no*.parquet')"]
FAIL = [f"read_text('{D}/x.bin')", f"parquet_schema('{D}/t.txt')", 'read_text()', f"parquet_metadata('{D}/a.parquet', 1)"]

def ours(q):
    p = subprocess.run([BIN, '--folder', D, q], capture_output=True)
    return p.returncode, list(csv.reader(io.StringIO(p.stdout.decode(), newline=''))), p.stderr.decode().strip()

bad, lacking = 0, set()
for f in SAME:
    want = con.execute(f'describe from {f}').fetchall()
    code, got, err = ours(f'describe from {f}')
    if code: bad += 1; print('FAILED', f, err); continue
    have = {r[0]: r[1] for r in got[1:]}
    lacking |= {c[0] for c in want if c[0] not in have}
    names = [c[0] for c in want if c[0] in have]
    if [have[n] for n in names] != [c[1] for c in want if c[0] in have] or set(have) - {c[0] for c in want}: bad += 1; print('TYPES', f, [(n, have[n]) for n in names if have[n] != dict((c[0], c[1]) for c in want)[n]], set(have) - {c[0] for c in want})
    # A file system may keep times finer than milliseconds.
    show = ', '.join(f"date_trunc('second', {n})::varchar" if n == 'last_modified' else f'"{n}"::varchar' for n in names)
    # DuckDB prints the byte of the width.
    a = [[('NULL' if v is None else v.replace('bitWidth= ', 'bitWidth=32')) for v in r] for r in con.execute(f'select {show} from {f}').fetchall()]
    code, b, err = ours(f'select {show} from {f}')
    if code: bad += 1; print('FAILED', f, err); continue
    if a != b[1:]:
        bad += 1; print('DIFFERENT', f, len(a), len(b) - 1)
        seen = set()
        for x, y in zip(a, b[1:]):
            for n, u, v in zip(names, x, y):
                if u != v and n not in seen: seen.add(n); print('  ', n, x[1], '| duckdb', repr(u)[:120], '| ours', repr(v)[:120])
for f in FAIL:
    try: con.execute(f'from {f}').fetchall(); print('DUCKDB TAKES', f); bad += 1
    except Exception: pass
    code, _, err = ours(f'from {f}')
    if code == 0 or 'panic' in err or 'trap' in err: bad += 1; print('SHOULD FAIL', f, err)
    elif '-v' in sys.argv: print(f, '=>', err)
if '-v' in sys.argv: print('lacking', sorted(lacking))
print(f'file views {len(SAME) + len(FAIL)} bad {bad}')
sys.exit(bad > 0)
