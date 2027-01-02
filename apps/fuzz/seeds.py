"""seeds.py TARGET DIR: writes small valid inputs for a fuzz target into DIR, always the same ones.

Tables also get DIR.fixture, the other files, and SQL gets DIR.dict, words for libFuzzer to insert."""
import base64, datetime, decimal, hashlib, hmac, io, itertools, json, os, re, struct, sys, zlib
import fastavro, pyarrow as pa, pyarrow.orc as orc, pyarrow.parquet as pq

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../..')

def rows(n):
    """A table with a column of each type, with nulls."""
    def col(f, typ, step=7): return pa.array([None if i % step == 3 else f(i) for i in range(n)], typ)
    day = datetime.datetime(2024, 1, 1)
    return {
        'i': col(lambda i: i * 3 - 5, pa.int32()), 'l': col(lambda i: i * i * 1000003, pa.int64()), 'k': pa.array([i % 5 for i in range(n)], pa.int64()),
        'y': col(lambda i: i % 100, pa.int8()), 'u': col(lambda i: i * 9, pa.uint32()), 'b': col(lambda i: i % 3 == 0, pa.bool_()),
        'f': col(lambda i: i / 4, pa.float32()), 'd': col(lambda i: i / 7, pa.float64()), 'h': pa.array([float(i) for i in range(n)], pa.float32()).cast(pa.float16()),
        's': col(lambda i: 'ab' * (i % 4) + str(i % 6), pa.string()), 'x': col(lambda i: bytes([i % 256] * (i % 9)), pa.binary()), 'w': col(lambda i: bytes([i % 256] * 16), pa.binary(16)),
        'm': col(lambda i: decimal.Decimal(i) / 100, pa.decimal128(9, 2)), 'n': col(lambda i: decimal.Decimal(i) * 10**20, pa.decimal128(38, 4)),
        'e': col(lambda i: day.date() + datetime.timedelta(i), pa.date32()), 't': col(lambda i: day + datetime.timedelta(seconds=i), pa.timestamp('us')),
        'z': col(lambda i: day + datetime.timedelta(seconds=i), pa.timestamp('ms', 'UTC')), 'q': col(lambda i: i * 1000, pa.time64('us')),
    }

def nested(n):
    return {
        'a': pa.array([None if i % 5 == 2 else [i, None, i + 1][:i % 4] for i in range(n)], pa.list_(pa.int64())),
        'v': pa.array([[i / 2, i / 3, 1.0] for i in range(n)], pa.list_(pa.float32())),
        'g': pa.array([[['p', None], [], None][: i % 4] for i in range(n)], pa.list_(pa.list_(pa.string()))),
        'r': pa.array([None if i % 6 == 1 else {'c': i, 'o': {'s': str(i), 'l': [i] * (i % 3)}} for i in range(n)],
                      pa.struct([('c', pa.int32()), ('o', pa.struct([('s', pa.string()), ('l', pa.list_(pa.int32()))]))])),
        'j': pa.array([[(str(k), k) for k in range(i % 3)] for i in range(n)], pa.map_(pa.string(), pa.int64())),
    }

def parquet(put):
    def write(name, cols, **how):
        sink = pa.BufferOutputStream()
        pq.write_table(pa.table(cols), sink, **{'compression': 'none', 'use_dictionary': False, **how})
        put(name, sink.getvalue().to_pybytes())
    all = rows(20)
    for c in all:
        write(f'plain-{c}', {c: all[c]})
        write(f'dict-{c}', {c: all[c]}, use_dictionary=c not in 'bh')
        write(f'v2-{c}', {c: all[c]}, data_page_version='2.0', write_page_index=True)
    for c, encodings in [('i', 'DELTA_BINARY_PACKED BYTE_STREAM_SPLIT'), ('l', 'DELTA_BINARY_PACKED BYTE_STREAM_SPLIT'), ('f', 'BYTE_STREAM_SPLIT'), ('d', 'BYTE_STREAM_SPLIT'), ('b', 'RLE'),
                         ('s', 'DELTA_LENGTH_BYTE_ARRAY DELTA_BYTE_ARRAY'), ('x', 'DELTA_LENGTH_BYTE_ARRAY DELTA_BYTE_ARRAY'), ('w', 'BYTE_STREAM_SPLIT DELTA_BYTE_ARRAY'), ('n', 'BYTE_STREAM_SPLIT')]:
        for e in encodings.split(): write(f'{e.lower()}-{c}', {c: all[c]}, column_encoding={c: e}, data_page_version='2.0' if e == 'RLE' else '1.0')
    for codec, v in itertools.product(['snappy', 'gzip', 'zstd', 'lz4'], ['1.0', '2.0']):
        write(f'{codec}-{v[0]}', {c: all[c] for c in 'ls'}, compression=codec, data_page_version=v)
        write(f'{codec}-dict-{v[0]}', {'s': all['s']}, compression=codec, data_page_version=v, use_dictionary=True)
    for c, a in nested(12).items():
        for v in ['1.0', '2.0']: write(f'nested-{c}-{v[0]}', {c: a}, data_page_version=v, use_dictionary=v == '2.0')
    many = rows(300)
    write('pages', {c: many[c] for c in 'lks'}, data_page_size=64, write_batch_size=16, write_page_index=True, row_group_size=150, use_dictionary=['s'])
    write('bloom-free-groups', {c: many[c] for c in 'ks'}, row_group_size=50, store_schema=False)
    write('empty', {c: pa.array([], a.type) for c, a in rows(1).items()})
    write('checksums', {'l': all['l']}, write_page_checksum=True)
    variants(put)

def variants(put):
    """Columns annotated VARIANT, whole and taken apart into typed columns. DuckDB writes those at the top. In lists and structs pyarrow does, without the annotation."""
    import duckdb, tempfile
    con = duckdb.connect()
    con.execute('set threads = 1')
    con.execute("""create table t as select i::int i, v::json::variant v from (values (0, '{"a": 1, "l": [1, "x", null], "n": {"k": "p"}}'), (1, '{"a": "one", "l": [], "n": {"k": "q", "z": true}, "b": [2.5]}'), (2, null),
        (3, '[1, [2, 3], {"a": null}]'), (4, '7'), (5, '"text"'), (6, 'null'), (7, '{"a": 5, "l": [3]}')) x(i, v)""")
    con.execute("insert into t values (8, date '2024-02-29'::variant), (9, 1.25::decimal(9, 2)::variant), (10, timestamp '2024-01-01 00:00:01'::variant), (11, 'ab'::blob::variant), (12, 2.5::double::variant)")
    with tempfile.TemporaryDirectory() as d:
        for name, query, how in [('whole', 'from t', "shredding {'v': 'VARIANT'}"), ('guessed', 'from t where i in (0, 1, 7)', "parquet_version v1"), ('numbers', 'select i, i::variant v from t', "shredding {'v': 'BIGINT'}"),
                                 ('dictionary', 'select (i % 2)::varchar::variant v from t', 'parquet_version v2'), ('shredded', 'from t', "shredding {'v': 'STRUCT(a BIGINT, l BIGINT[], n STRUCT(k VARCHAR))'}")]:
            con.execute(f"copy ({query}) to '{d}/{name}' (format parquet, compression uncompressed, {how})")
            with open(f'{d}/{name}', 'rb') as f: put(f'variant-{name}', f.read())
            if name not in ('whole', 'shredded'): continue
            v = pq.read_table(f'{d}/{name}')['v'].combine_chunks()
            v, n = getattr(v, 'storage', v), len(v)
            some = pa.array(range(n), pa.int32())
            for kind, a in {'list': pa.ListArray.from_arrays(pa.array([0, 0, 3, *range(4, n + 1), n], pa.int32()), v), 'struct': pa.StructArray.from_arrays([v, some], names=['v', 'i']),
                            'map': pa.MapArray.from_arrays(pa.array([*range(0, n, 2), n], pa.int32()), some.cast(pa.string()), v)}.items():
                sink = pa.BufferOutputStream()
                pq.write_table(pa.table({'c': a}), sink, compression='none', store_schema=False, use_dictionary=kind == 'map')
                put(f'variant-{name}-{kind}', annotated(sink.getvalue().to_pybytes(), {'v', 'element', 'value'}))

def annotated(b, names):
    """The Parquet file `b` with the annotation VARIANT on each group in `names` that starts with a field `metadata`."""
    size = int.from_bytes(b[-8:-4], 'little')
    meta, _ = thrift(b[:-8], len(b) - 8 - size, 12)
    schema = next(v for k, (_, v) in meta if k == 2)[1]
    for e, first in zip(schema, schema[1:]):
        has, leads = dict(e), dict(first)
        if 5 in has and has[4][1].decode() in names and leads[4][1] == b'metadata': e.append((10, (12, [(16, (12, [(1, (3, 1))]))])))
    foot = unthrift(12, meta)
    return b[:-8 - size] + foot + struct.pack('<I', len(foot)) + b'PAR1'

def varint(n): return bytes([n]) if n < 128 else bytes([n & 127 | 128]) + varint(n >> 7)

def thrift(b, at, kind):
    """The value of Thrift's compact protocol at `at`, and where it ends. A struct is [(field, (kind, value))], a list (kind, values)."""
    def number(at):
        n = shift = 0
        while True:
            n |= (b[at] & 127) << shift
            at, shift = at + 1, shift + 7
            if b[at - 1] < 128: return n, at
    if kind in (1, 2): return kind == 1, at
    if kind == 3: return b[at], at + 1
    if kind in (4, 5, 6):
        n, at = number(at)
        return n >> 1 ^ -(n & 1), at
    if kind == 7: return b[at:at + 8], at + 8
    if kind == 8:
        n, at = number(at)
        return b[at:at + n], at + n
    if kind == 9:
        n, of, at, out = b[at] >> 4, b[at] & 15, at + 1, []
        if n == 15: n, at = number(at)
        for _ in range(n):
            v, at = (b[at] == 1, at + 1) if of in (1, 2) else thrift(b, at, of)
            out.append(v)
        return (of, out), at
    assert kind == 12, kind
    out, last = [], 0
    while b[at]:
        step, of, at = b[at] >> 4, b[at] & 15, at + 1
        if step: last += step
        else: last, at = thrift(b, at, 4)
        v, at = thrift(b, at, of)
        out.append((last, (of, v)))
    return out, at + 1

def unthrift(kind, v):
    """What [[thrift]] reads as `v`."""
    if kind in (1, 2): return b''
    if kind == 3: return bytes([v])
    if kind in (4, 5, 6): return varint(v << 1 if v >= 0 else (-v << 1) - 1)
    if kind == 7: return v
    if kind == 8: return varint(len(v)) + v
    if kind == 9: return bytes([min(len(v[1]), 15) << 4 | v[0]]) + (varint(len(v[1])) if len(v[1]) > 14 else b'') + b''.join(bytes([2 - x]) if v[0] in (1, 2) else unthrift(v[0], x) for x in v[1])
    out, last = b'', 0
    for k, (of, x) in v:
        of = 2 - x if of in (1, 2) else of
        out += (bytes([k - last << 4 | of]) if 0 < k - last < 16 else bytes([of]) + unthrift(4, k)) + unthrift(of, x)
        last = k
    return out + b'\0'

DOCS = os.path.join(ROOT, 'docs')

def documented():
    """The statements in the documentation's examples of functions."""
    for name in sorted(os.listdir(os.path.join(DOCS, 'functions'))):
        for block in re.findall(r'```sql\n(.*?)```', open(os.path.join(DOCS, 'functions', name), encoding='utf-8').read(), re.S):
            for part in re.sub(r' *--.*', '', block).split(';'):
                if 7 < len(part.strip()) < 400: yield part.strip()

def words():
    """Names and signs for libFuzzer to put into statements."""
    out = set(re.findall(r'\[`(\w+)`\]', open(os.path.join(DOCS, 'functions-list.md'), encoding='utf-8').read()))
    for name in ['lexer', 'parser']: out |= set(re.findall(r'"([a-z_]{2,20})"', open(os.path.join(ROOT, f'pkg/sql/{name}.blood'), encoding='utf-8').read()))
    out |= {'::int', '::varchar', '::double', '::decimal(38, 9)', '::timestamp', '::timestamptz', '::date', '::time', '::interval', '::uuid', '::blob', '::hugeint', '::utinyint', '::bit', '::json', '::float', '::int[]', '::smallint',
            'null', '-1', '0', '9223372036854775807', '-9223372036854775808', "'nan'::double", "'inf'::float", "''", "'é'", "'{\"a\":[1]}'", '[]', '[1, null]', 'é', '😀', '{a: 1}', 'map {1: 2}', "date '2024-02-29'", "interval '1 month'", '1e308', '0.1', 'x -> x + 1', 'over ()',
            'over (order by l rows between 1 preceding and 1 following)', ' || ', ' + ', ' - ', ' * ', ' / ', ' // ', ' % ', ' ** ', ' << ', ' >> ', ' & ', ' | ', '~', ' = ', ' < ', ' >= ', ' and ', ' or ', 'not ', ' is distinct from ', '(select l from t limit 1)', 'i', 'l', 's', 'd', 'b', 'e', 't', 'm', 'x', 'f'}
    return '\n'.join('"' + ''.join(f'\\x{b:02x}' if b in b'"\\' or b > 126 else chr(b) for b in w.encode()) + '"' for w in sorted(out))

# What repeats in a deep or long statement: what stands before the core, after it, and the core.
NESTS = {
    'parens': ('(', ')', '1'), 'not': ('NOT ', '', 'true'), 'minus': ('- ', '', 'l'), 'tilde': ('~', '', 'l'), 'casts': ('', '::int', '1'), 'list': ('[', ']', 'l'), 'struct': ('{a: ', '}', 'l'), 'field': ('', '.a', 's'), 'item': ('', '[1]', 's'),
    'case': ('CASE WHEN b THEN ', ' ELSE 0 END', 'l'), 'else': ('CASE WHEN l = 3 THEN 1 ELSE ', ' END', '0'), 'call': ('abs(', ')', 'l'), 'coalesce': ('coalesce(NULL, ', ')', 'l'), 'scalar': ('(SELECT ', ')', '1'), 'exists': ('EXISTS (SELECT 1 FROM t WHERE ', ')', 'b'),
    'in': ('l IN (SELECT l FROM t WHERE ', ')', 'b'), 'lambda': ('list_transform([1], x -> ', ')[1]', '1'), 'json': ("'", "'::json", '1'), 'right': ('1 + (', ')', 'l'), 'cast': ('CAST(', ' AS VARCHAR)', 'l'), 'between': ('l BETWEEN 0 AND (', ')::int', '1'),
    'plus': ('', ' + l', 'l'), 'and': ('', ' AND l > 0', 'b'), 'or': ('', ' OR l = 7', 'b'), 'concat': ('', " || 'a'", 's'), 'power': ('', ' ** 1', 'l'), 'like': ('', " LIKE 'a%'", 's'), 'is': ('', ' IS NULL', 'l'), 'mixed': ('(NOT (', ') OR b)', 'b'),
}

def nested_sql(put, texts):
    """Statements that nest deeper or are longer than people write them."""
    for n in texts:
        for name, (a, z, core) in NESTS.items():
            put(f'deep-{name}-{n}', f'SELECT {a * n}{core}{z * n} FROM t'.encode())
            put(f'where-{name}-{n}', f'SELECT l FROM t WHERE ({a * n}{core}{z * n}) IS NOT NULL'.encode())
        for name, text in {
            'from': 'SELECT * FROM ' + '(SELECT * FROM ' * n + 't' + ')' * n, 'union': 'SELECT 1' + ' UNION ALL SELECT 1' * n, 'except': 'SELECT l FROM t' + ' EXCEPT SELECT 1' * n, 'inside': '(' * n + 'SELECT 1' + ')' * n,
            'with': 'WITH ' + ', '.join(['c0 AS (SELECT l FROM t)'] + [f'c{k} AS (SELECT l FROM c{k - 1})' for k in range(1, n)]) + f' SELECT * FROM c{n - 1}', 'within': 'WITH a AS (' * n + 'SELECT 1' + ') SELECT * FROM a' * n,
            'join': 'SELECT count(*) FROM t' + ' NATURAL JOIN t' * min(n, 40), 'comma': 'SELECT 1 FROM ' + ', '.join(f'(SELECT 1) x{k}' for k in range(n)), 'lateral': 'SELECT * FROM (SELECT 1 a)' + ''.join(f', LATERAL (SELECT a + 1 b{k})' for k in range(n)),
            'columns': 'SELECT ' + ', '.join(f'l + {k} c{k}' for k in range(n)) + ' FROM t', 'items': f'SELECT l IN ({", ".join(map(str, range(n)))}) FROM t', 'values': 'VALUES ' + ', '.join(f'({k})' for k in range(n)), 'aggregates': 'SELECT ' + ', '.join(f'sum(l + {k})' for k in range(n)) + ' FROM t',
            'type': 'SELECT NULL::INT' + '[]' * n, 'structs': 'SELECT NULL::' + 'STRUCT(a ' * n + 'INT' + ')' * n, 'json': "SELECT '" + '[' * n + ']' * n + "'::JSON", 'objects': "SELECT '" + '{"a":' * n + '1' + '}' * n + "'::JSON->'$.a.a'", 'text': "SELECT '" + '[' * n + ']' * n + "'::INT[][]",
            'when': 'SELECT CASE ' + ' '.join(f'WHEN l = {k} THEN {k}' for k in range(n)) + ' END FROM t', 'groups': 'SELECT count(*) FROM t GROUP BY ' + ', '.join(f'l + {k}' for k in range(n)), 'order': 'SELECT l FROM t ORDER BY ' + ', '.join(f'l + {k}' for k in range(n)),
            'comment': '/*' * n + '*/' * n + ' SELECT 1', 'windows': 'SELECT ' + ', '.join(f'sum(l) OVER (ORDER BY i + {k})' for k in range(min(n, 60))) + ' FROM t', 'regex': "SELECT regexp_matches(s, '" + '(' * n + 'a' + ')*' * n + "') FROM t", 'name': 'SELECT 1 AS "' + 'a' * n + '"',
            'explain': 'EXPLAIN SELECT ' + '(' * n + '1' + ')' * n, 'path': 'SELECT ' + 'a.' * n + 'a FROM t', 'pivot': 'PIVOT t ON i IN (' + ', '.join(map(str, range(n))) + ') USING sum(l)'}.items(): put(f'long-{name}-{n}', text.encode())

def sql_text(put):
    nested_sql(put, [30, 300, 3000])
    asked(put)

def asked(put):
    """The statements in the tests of the parser and the engine."""
    seen = 0
    for base, _, files in sorted(os.walk(os.path.join(ROOT, 'pkg'))):
        for f in sorted(files):
            if f.endswith('_tests.blood') and ('/sql' in base or '/engine' in base):
                for part in open(os.path.join(base, f), encoding='utf-8').read().split('"')[1::2]:
                    # Those that test cancelling take minutes by themselves.
                    if 'levenshtein(repeat(' in part or 'select i + 1 from t)' in part.lower(): continue
                    if 20 < len(part) < 400 and part.lower().startswith(('select', 'with', 'create', 'insert', 'merge', 'update', 'from', 'alter', 'call', 'copy', 'pivot')):
                        put(f'q{seen}', part.replace('\\n', '\n').encode())
                        seen += 1

# ---- Iceberg tables: an input is one file of a table, and the other files are the target's fixture ----

# As SIZE_MARK in fuzz.blood, read as Avro does.
SIZE = sum((b & 127) << (7 * k) for k, b in enumerate([0xda, 0xdb, 0xdc, 0xdd, 0x05])) >> 1
KINDS = {'i': 'int', 'l': 'long', 's': 'string', 'd': 'double', 'b': 'boolean', 'e': 'date', 't': 'timestamp', 'm': 'decimal(9,2)', 'x': 'binary', 'f': 'float'}
IDS = {c: k + 1 for k, c in enumerate(KINDS)}

def opt(typ): return ['null', typ]
def field(name, typ, id): return {'name': name, 'type': typ, 'field-id': id}
def pairs(id, value): return opt({'type': 'array', 'logicalType': 'map', 'items': {'type': 'record', 'name': f'p{id}', 'fields': [field('key', 'int', id + 1), field('value', value, id + 2)]}})

ENTRY = {'type': 'record', 'name': 'manifest_entry', 'fields': [
    field('status', 'int', 0), field('snapshot_id', opt('long'), 1), field('sequence_number', opt('long'), 3), field('file_sequence_number', opt('long'), 4),
    field('data_file', {'type': 'record', 'name': 'r2', 'fields': [
        field('content', 'int', 134), field('file_path', 'string', 100), field('file_format', 'string', 101), field('partition', {'type': 'record', 'name': 'r102', 'fields': [field('i_bucket', opt('int'), 1000)]}, 102),
        field('record_count', 'long', 103), field('file_size_in_bytes', 'long', 104), field('column_sizes', pairs(117, 'long'), 108), field('value_counts', pairs(119, 'long'), 109),
        field('null_value_counts', pairs(121, 'long'), 110), field('lower_bounds', pairs(126, 'bytes'), 125), field('upper_bounds', pairs(129, 'bytes'), 128),
        field('split_offsets', opt({'type': 'array', 'items': 'long', 'element-id': 133}), 132), field('equality_ids', opt({'type': 'array', 'items': 'int', 'element-id': 136}), 135), field('sort_order_id', opt('int'), 140),
        field('first_row_id', opt('long'), 142), field('referenced_data_file', opt('string'), 143), field('content_offset', opt('long'), 144), field('content_size_in_bytes', opt('long'), 145)]}, 2)]}
LISTED = {'type': 'record', 'name': 'manifest_file', 'fields': [
    field('manifest_path', 'string', 500), field('manifest_length', 'long', 501), field('partition_spec_id', 'int', 502), field('content', 'int', 517), field('sequence_number', 'long', 515), field('min_sequence_number', 'long', 516),
    field('added_snapshot_id', 'long', 503), field('added_files_count', 'int', 504), field('existing_files_count', 'int', 505), field('deleted_files_count', 'int', 506), field('added_rows_count', 'long', 512),
    field('existing_rows_count', 'long', 513), field('deleted_rows_count', 'long', 514),
    field('partitions', opt({'type': 'array', 'element-id': 508, 'items': {'type': 'record', 'name': 'r508', 'fields': [field('contains_null', 'boolean', 509), field('contains_nan', opt('boolean'), 518), field('lower_bound', opt('bytes'), 510), field('upper_bound', opt('bytes'), 511)]}}), 507)]}

def avro(typ, rows, codec='null', /, **meta):
    out = io.BytesIO()
    fastavro.writer(out, fastavro.parse_schema(typ), rows, codec=codec, sync_marker=b'S' * 16, metadata={k.replace('_', '-'): v for k, v in meta.items()})
    return out.getvalue()

SCHEMA = {'type': 'struct', 'schema-id': 0, 'fields': [{'id': IDS[c], 'name': c, 'required': False, 'type': t} for c, t in KINDS.items()]}
SPEC = [{'name': 'i_bucket', 'transform': 'bucket[4]', 'source-id': 1, 'field-id': 1000}]

def entry(path, form, rows, size, content=0, **more):
    f = {'content': content, 'file_path': path, 'file_format': form, 'partition': {'i_bucket': None}, 'record_count': rows, 'file_size_in_bytes': size, **more}
    return {'status': 1, 'snapshot_id': 1, 'sequence_number': 2 if content else 1, 'file_sequence_number': 2 if content else 1, 'data_file': f}

def manifest(entries, codec='null', content='data'): return avro(ENTRY, entries, codec, schema=json.dumps(SCHEMA), partition_spec=json.dumps(SPEC), partition_spec_id='0', format_version='2', content=content)

def listed(parts, codec='null'):
    rows = [{'manifest_path': p, 'manifest_length': n, 'partition_spec_id': 0, 'content': c, 'sequence_number': 1 + c, 'min_sequence_number': 1, 'added_snapshot_id': 1, 'added_files_count': 1, 'existing_files_count': 0,
             'deleted_files_count': 0, 'added_rows_count': 20, 'existing_rows_count': 0, 'deleted_rows_count': 0,
             'partitions': [{'contains_null': True, 'contains_nan': False, 'lower_bound': None, 'upper_bound': None}]} for p, n, c in parts]
    return avro(LISTED, rows, codec, format_version='2')

def metadata(version=3, **more):
    snap = {'sequence-number': 2, 'snapshot-id': 1, 'timestamp-ms': 1700000000000, 'summary': {'operation': 'append', 'total-records': '20'}, 'manifest-list': f'{PLACE}/metadata/snap.avro', 'schema-id': 0, 'first-row-id': 0, 'added-rows': 20}
    return json.dumps({'format-version': version, 'table-uuid': '7ce3b1db-13b8-49b8-85b7-6ae607c09d87', 'location': PLACE, 'last-sequence-number': 2, 'last-updated-ms': 1700000000000, 'last-column-id': 10, 'current-schema-id': 0,
        'schemas': [SCHEMA], 'default-spec-id': 0, 'partition-specs': [{'spec-id': 0, 'fields': SPEC}], 'last-partition-id': 1000, 'default-sort-order-id': 0, 'sort-orders': [{'order-id': 0, 'fields': []}],
        'properties': {'schema.name-mapping.default': json.dumps([{'field-id': i, 'names': [c]} for c, i in IDS.items()])}, 'current-snapshot-id': 1, 'next-row-id': 20, 'snapshots': [snap],
        'snapshot-log': [{'timestamp-ms': 1700000000000, 'snapshot-id': 1}], 'metadata-log': [], 'refs': {'main': {'snapshot-id': 1, 'type': 'branch'}}, **more}).encode()

def data(n=20):
    t = pa.table({c: a for c, a in rows(n).items() if c in KINDS}).select(list(KINDS))
    return t.cast(pa.schema([pa.field(c, t.schema.field(c).type, metadata={'PARQUET:field_id': str(IDS[c])}) for c in KINDS]))

def as_parquet(t, **how):
    out = pa.BufferOutputStream()
    pq.write_table(t, out, **{'compression': 'none', **how})
    return out.getvalue().to_pybytes()

def as_orc(t, **how):
    out = pa.BufferOutputStream()
    orc.write_table(t, out, **how)
    return out.getvalue().to_pybytes()

def as_avro(t, codec='null'):
    typ = {'date': {'type': 'int', 'logicalType': 'date'}, 'timestamp': {'type': 'long', 'logicalType': 'timestamp-micros', 'adjust-to-utc': False}, 'decimal(9,2)': {'type': 'bytes', 'logicalType': 'decimal', 'precision': 9, 'scale': 2}, 'binary': 'bytes'}
    return avro({'type': 'record', 'name': 'table', 'fields': [field(c, opt(typ.get(k, k)), IDS[c]) for c, k in KINDS.items()]}, t.to_pylist(), codec)

def roaring(positions):
    """A 64-bit bitmap of one bucket, in arrays."""
    keys = sorted({p >> 16 for p in positions})
    sets = [[p & 65535 for p in sorted(positions) if p >> 16 == k] for k in keys]
    head = struct.pack('<II', 12346, len(keys)) + b''.join(struct.pack('<HH', k, len(s) - 1) for k, s in zip(keys, sets))
    at = len(head) + 4 * len(keys)
    for s in sets:
        head += struct.pack('<I', at)
        at += 2 * len(s)
    return struct.pack('<QI', 1, 0) + head + b''.join(struct.pack(f'<{len(s)}H', *s) for s in sets)

def runs(spans):
    head = struct.pack('<I', 12347 | (len(spans) - 1) << 16) + b'\xff' * ((len(spans) + 7) // 8) + b''.join(struct.pack('<HH', k, b - a) for k, (a, b) in enumerate(spans))
    if len(spans) >= 4: head += b''.join(struct.pack('<I', len(head) + 4 * len(spans) + 6 * k) for k in range(len(spans)))
    return struct.pack('<QI', 1, 0) + head + b''.join(struct.pack('<HHH', 1, a, b - a) for a, b in spans)

PLACE, DATA, DELETES = '/w/t', '/w/t/data/f', '/w/t/data/d'

def table(put, lay, slot, files, seeds, form='PARQUET', deletes=()):
    """Lays out a table whose file `slot` is the input. `files` has the other files of data; sizes of the input are SIZE."""
    given = {f'{PLACE}/metadata/v1.metadata.json': metadata(), f'{PLACE}/metadata/version-hint.text': b'1', **files}
    def size(p): return SIZE if p == slot else len(given[p])
    parts = [(f'{PLACE}/metadata/m0.avro', 0, [entry(f'{DATA}.{form.lower()}', form, 20, size(f'{DATA}.{form.lower()}'))])]
    if deletes: parts.append((f'{PLACE}/metadata/m1.avro', 1, [entry(*d[:3], size(d[0]), *d[3:4], **{k: size(d[0]) if v == 'size' else v for k, v in d[4].items()}) for d in deletes]))
    for p, content, es in parts: given.setdefault(p, manifest(es, content='deletes' if content else 'data'))
    given.setdefault(f'{PLACE}/metadata/snap.avro', listed([(p, size(p), c) for p, c, _ in parts]))
    given.pop(slot, None)
    lay([(slot, b'')] + sorted(given.items()))
    for name, b in seeds.items(): put(name, b)
    return given

def table_parquet(put, lay):
    t = data()
    table(put, lay, f'{DATA}.parquet', {}, {'plain': as_parquet(t, use_dictionary=False), 'dict': as_parquet(t), 'v2': as_parquet(t, data_page_version='2.0', write_page_index=True), 'zstd': as_parquet(t, compression='zstd'),
          'few': as_parquet(t.select(['l', 's'])), 'pages': as_parquet(data(300), data_page_size=64, write_batch_size=16, write_page_index=True, row_group_size=100)})

def table_orc(put, lay):
    t = data()
    table(put, lay, f'{DATA}.orc', {}, {**{f'{k}-{len(cs)}': as_orc(t.select(cs), compression=k) for k in ['uncompressed', 'zlib', 'snappy', 'lz4', 'zstd'] for cs in [list(KINDS), ['l'], ['s'], ['l', 's']]},
          **{c: as_orc(t.select([c])) for c in KINDS}, 'dict': as_orc(data(300), dictionary_key_size_threshold=1.0), 'old': as_orc(t, file_version='0.11')}, 'ORC')

def table_avro(put, lay):
    t = data()
    table(put, lay, f'{DATA}.avro', {}, {k: as_avro(t, k) for k in ['null', 'deflate']} | {'more': as_avro(data(100))}, 'AVRO')

def deletes(put, lay, name, form, content, seeds, **more):
    path = f'{DELETES}.{name}'
    return table(put, lay, path, {f'{DATA}.parquet': as_parquet(data())}, seeds, deletes=[(path, form, 3, content, more)])

def position_deletes(put, lay):
    def of(ps): return pa.table({'file_path': pa.array([f'{DATA}.parquet'] * len(ps)), 'pos': pa.array(ps, pa.int64())}, schema=pa.schema([
        pa.field('file_path', pa.string(), False, {'PARQUET:field_id': '2147483546'}), pa.field('pos', pa.int64(), False, {'PARQUET:field_id': '2147483545'})]))
    deletes(put, lay, 'parquet', 'PARQUET', 1, {'plain': as_parquet(of([1, 4, 7]), use_dictionary=False), 'dict': as_parquet(of([0, 19])), 'v2': as_parquet(of(list(range(15))), data_page_version='2.0', write_page_index=True)})

def equality_deletes(put, lay):
    t = data()
    deletes(put, lay, 'parquet', 'PARQUET', 2, {'one': as_parquet(t.select(['l'])[2:6]), 'two': as_parquet(t.select(['l', 's'])[3:9], use_dictionary=False), 'null': as_parquet(t.select(['l'])[3:4])}, equality_ids=[2])

def vector(put, lay):
    # The blob alone is the file, since readers find it by its offset.
    seeds = {'few': roaring([1, 5, 7]), 'far': roaring([1, 6, 70000]), 'none': struct.pack('<Q', 0), 'runs': runs([(0, 2)]), 'many': runs([(k, k + 2) for k in range(5)]), 'all': roaring(range(20))}
    deletes(put, lay, 'puffin', 'PUFFIN', 1, seeds, content_offset=0, content_size_in_bytes='size', referenced_data_file=f'{DATA}.parquet')

def list_of_manifests(put, lay):
    made = table(lambda n, b: None, lambda parts: None, '', {f'{DATA}.parquet': as_parquet(data())}, {})
    b = made.pop('/w/t/metadata/snap.avro')
    table(put, lay, '/w/t/metadata/snap.avro', made, {'null': b, 'deflate': listed([('/w/t/metadata/m0.avro', len(made['/w/t/metadata/m0.avro']), 0)], 'deflate')})

def of_manifest(codec='null', **more):
    f = as_parquet(data())
    def pairs(v): return [{'key': i, 'value': v} for i in [1, 2, 3]]
    bounds = {'lower_bounds': [{'key': 1, 'value': struct.pack('<i', -5)}, {'key': 2, 'value': struct.pack('<q', 0)}, {'key': 3, 'value': b'0'}], 'upper_bounds': [{'key': 1, 'value': struct.pack('<i', 99)}, {'key': 2, 'value': struct.pack('<q', 1 << 40)}, {'key': 3, 'value': b'b'}]}
    return f, manifest([entry(f'{DATA}.parquet', 'PARQUET', 20, len(f), column_sizes=pairs(90), value_counts=pairs(20), null_value_counts=pairs(3), split_offsets=[4], sort_order_id=0, **bounds, **more)], codec)

def one_manifest(put, lay):
    f, b = of_manifest()
    table(put, lay, '/w/t/metadata/m0.avro', {f'{DATA}.parquet': f}, {'null': b, 'deflate': of_manifest('deflate')[1], 'numbered': of_manifest(first_row_id=100)[1]})

def table_metadata(put, lay):
    f, b = of_manifest()
    more = {'statistics': [{'snapshot-id': 1, 'statistics-path': '/w/t/metadata/s.puffin', 'file-size-in-bytes': 9, 'file-footer-size-in-bytes': 9, 'blob-metadata': [{'type': 'apache-datasketches-theta-v1', 'snapshot-id': 1, 'sequence-number': 1, 'fields': [1], 'properties': {'ndv': '5'}}]}],
            'refs': {'main': {'snapshot-id': 1, 'type': 'branch'}, 'old': {'snapshot-id': 1, 'type': 'tag', 'max-ref-age-ms': 5}},
            'sort-orders': [{'order-id': 1, 'fields': [{'transform': 'truncate[4]', 'source-id': 3, 'direction': 'desc', 'null-order': 'nulls-last'}]}], 'default-sort-order-id': 1}
    nested = {'last-column-id': 20, 'schemas': [{**SCHEMA, 'fields': SCHEMA['fields'] + [{'id': 11, 'name': 'r', 'required': False, 'initial-default': None, 'type': {'type': 'struct', 'fields': [
        {'id': 12, 'name': 'a', 'required': True, 'type': {'type': 'list', 'element-id': 13, 'element': 'long', 'element-required': False}},
        {'id': 14, 'name': 'm', 'required': False, 'type': {'type': 'map', 'key-id': 15, 'key': 'string', 'value-id': 16, 'value': 'uuid', 'value-required': True}}]}}, {'id': 17, 'name': 'n', 'required': False, 'type': 'int', 'initial-default': 7, 'write-default': 8}]}]}
    table(put, lay, '/w/t/metadata/v1.metadata.json', {f'{DATA}.parquet': f, '/w/t/metadata/m0.avro': b}, {'v3': metadata(), 'v2': metadata(2), 'v1': metadata(1), 'more': metadata(**more), 'nested': metadata(**nested)})

def sql_run(put, lay):
    f = as_parquet(data())
    table(lambda n, b: None, lay, '/w/none', {f'{DATA}.parquet': f}, {})
    names = {'id': 'i', 'k': 'l', 'v': 'l', 'a': 'i', 'x': 'l', 'g': 'b', 'name': 's', 'n': 'l', 'ts': 't', 'day': 'e'}
    for k, text in enumerate(documented()): put(f'd{k}', text.encode())
    def fit(name, b):
        text = b.decode()
        if len(text) < 300: put(name, re.sub(r'\b(from|join) \$?\w+', r'\1 t', re.sub(r'\b(' + '|'.join(names) + r')\b', lambda m: names[m[1]], text)).encode())
    asked(fit)
    nested_sql(put, [30, 300])

# Statements that keep text for later, or that cut it out of what was typed.
CHANGES = [
    "CREATE TABLE a (i INT PRIMARY KEY, s VARCHAR DEFAULT 'x' CHECK (s <> 'y'), n INT NOT NULL DEFAULT 1 + 2, UNIQUE (n)); INSERT INTO a (i, n) VALUES (1, 2), (2, 3); FROM a; INSERT INTO a VALUES (1, 'y', 5)",
    "CREATE TABLE a (i INT, s VARCHAR, CONSTRAINT low CHECK (i < 10 AND s IS NOT NULL), CONSTRAINT k UNIQUE (i, s)); INSERT INTO a VALUES (1, 'x'); INSERT INTO a VALUES (11, 'x'); INSERT INTO a VALUES (1, 'x')",
    "CREATE TABLE a (i INT PRIMARY KEY, s VARCHAR); INSERT INTO a VALUES (1, 'x'); INSERT INTO a VALUES (1, 'y'), (2, 'z') ON CONFLICT (i) DO UPDATE SET s = excluded.s || a.s WHERE a.i < 5; FROM a",
    "CREATE TABLE a (i INT UNIQUE, s VARCHAR); INSERT INTO a VALUES (1, 'x'); INSERT OR REPLACE INTO a VALUES (1, 'y'); INSERT OR IGNORE INTO a VALUES (1, 'z'); INSERT INTO a VALUES (1, 'z') ON CONFLICT DO NOTHING; FROM a",
    "CREATE TABLE a (i INT, j INT GENERATED ALWAYS AS (i * 2) VIRTUAL, s VARCHAR AS (i || 'x') STORED); INSERT INTO a (i) VALUES (1); FROM a", "CREATE TABLE a (i INT, j INT AS (i + 1)); INSERT INTO a VALUES (3); SELECT j FROM a",
    "CREATE TABLE a AS SELECT i, s FROM t; UPDATE a SET s = 'x' || s WHERE i > 3 RETURNING s; DELETE FROM a WHERE s LIKE 'x%' RETURNING *; FROM a",
    "CREATE TABLE a (i INT, s VARCHAR); MERGE INTO a USING t ON a.i = t.i WHEN MATCHED THEN UPDATE SET s = 'x' WHEN NOT MATCHED THEN INSERT (i, s) VALUES (t.i, 'n'); FROM a",
    "CREATE TABLE a (i INT, s VARCHAR); ALTER TABLE a ADD COLUMN n VARCHAR DEFAULT 'x'; ALTER TABLE a RENAME COLUMN s TO r; ALTER TABLE a ALTER COLUMN i TYPE BIGINT; ALTER TABLE a DROP COLUMN n; DESCRIBE a; ALTER TABLE a RENAME TO b; FROM b",
    "CREATE TABLE a (i INT); COMMENT ON TABLE a IS 'x'; COMMENT ON COLUMN a.i IS 'y'; SELECT comment FROM duckdb_tables(); SHOW TABLES", "ALTER TABLE t SET DEFAULT 1", "CREATE TABLE a (s VARCHAR); ALTER TABLE a ALTER s SET DEFAULT 'x'; INSERT INTO a DEFAULT VALUES; FROM a",
    "CREATE VIEW v AS SELECT i AS \"a b\", 'x' AS c FROM t WHERE s <> 'y'; FROM v; SELECT sql FROM duckdb_views(); DROP VIEW v", "CREATE OR REPLACE VIEW v (a, b) AS SELECT i, s FROM t; SELECT a FROM v WHERE b = 'x'", "CREATE TEMP TABLE a AS SELECT 'x' s; FROM a",
    "CREATE MACRO f(a, b := 'x') AS a || b; SELECT f('y'), f(s, b := 'z') FROM t", "CREATE MACRO f(a) AS TABLE SELECT i, a AS b FROM t; FROM f('x')", "CREATE SEQUENCE q START 5 INCREMENT 2; SELECT nextval('q'), currval('q'); DROP SEQUENCE q",
    "CREATE TYPE m AS ENUM ('a', 'b'); SELECT 'a'::m; CREATE TABLE a (x m); INSERT INTO a VALUES ('b'); FROM a", "CREATE TYPE p AS STRUCT(a INT, b VARCHAR); SELECT {a: 1, b: 'x'}::p", "PREPARE p AS SELECT s FROM t WHERE s = $1; EXECUTE p('x'); DEALLOCATE p", "PREPARE p AS SELECT $a || 'x'; EXECUTE p(a := 'y')",
    "SET VARIABLE v = 'x'; SELECT getvariable('v')", "SET TimeZone = 'Europe/Paris'; SELECT current_setting('TimeZone')", "CREATE SCHEMA n; CREATE TABLE n.a (i INT); INSERT INTO n.a VALUES (1); FROM n.a; DROP SCHEMA n CASCADE", "BEGIN; CREATE TABLE a (s VARCHAR); INSERT INTO a VALUES ('x'); ROLLBACK; FROM a",
    "COPY (SELECT s, i FROM t) TO '/o.csv' (HEADER, DELIMITER '|', QUOTE '\"', NULL 'n'); FROM read_csv('/o.csv', delim = '|', nullstr = 'n')", "COPY t TO '/o.json' (FORMAT json); FROM '/o.json'", "COPY (SELECT s FROM t) TO '/o' (FORMAT parquet, PARTITION_BY (s)); FROM '/o/*/*.parquet'",
    "CREATE TABLE a (s VARCHAR); COPY (SELECT 'x') TO '/o.csv'; COPY a FROM '/o.csv'; FROM a", "SELECT s AS a, count(*) FILTER (WHERE i > 1) b FROM t GROUP BY ALL HAVING count(*) > 0 ORDER BY a COLLATE NOCASE LIMIT 5", "SELECT * EXCLUDE (s) REPLACE (i + 1 AS i) RENAME (l AS m) FROM t", "SELECT COLUMNS('[il]') FROM t",
    "PIVOT t ON s IN ('ab1', 'x') USING sum(i) AS n GROUP BY b", "UNPIVOT (SELECT i a, i b FROM t) ON a, b INTO NAME n VALUE v", "SELECT s SIMILAR TO 'a.*', s LIKE 'a#%' ESCAPE '#', s ILIKE '%B%', s GLOB 'a*' FROM t", "SELECT sum(i) OVER w FROM t WINDOW w AS (PARTITION BY s ORDER BY l)",
    "SELECT * FROM t MATCH_RECOGNIZE (ORDER BY i MEASURES last(x.i) AS e PATTERN (x y+) DEFINE y AS y.i > x.i)", "SELECT E'a\\n' || U&'\\0041' || $$b$$ || $q$c$q$ || x'41'::VARCHAR", "SELECT {'a': 1, \"b c\": 'x'}.\"b c\", map {'k': 'v'}['k'], [x || 'y' for x in ['a'] if x <> 'b']",
    "SELECT list_transform(['a'], lambda x: x || 'b'), list_filter([1], x -> x > 0)", "SELECT '{\"a\": {\"b\": \"x\"}}'::JSON->'a'->>'b', json_extract('{\"a\": 1}', '$.\"a\"')", "SELECT a.s FROM t a JOIN t b USING (i) WHERE a.s = 'ab1' UNION ALL BY NAME SELECT 'x' AS s", "WITH RECURSIVE c(n, p) AS (SELECT 1, 'a' UNION ALL SELECT n + 1, p || 'b' FROM c WHERE n < 3) FROM c",
    "SELECT DATE '2024-01-01', INTERVAL '1 day', TIMESTAMP '2024-01-01 10:00', TIME '10:00', strftime(DATE '2024-01-01', '%Y-%B'), strptime('2024-01-01', '%Y-%m-%d'), format('{} {:d}', 'x', 5), printf('%s', 'x')", "EXPLAIN SELECT s FROM t WHERE s = 'x'", "SUMMARIZE t", "DESCRIBE SELECT s AS a FROM t",
    "CREATE INDEX x ON t USING fts (s) WITH (stemmer = 'english'); SELECT s FROM t WHERE match_bm25(s, 'ab1'); DROP INDEX x", "ATTACH '/w' AS w (TYPE iceberg); USE w; DETACH w", "CREATE SECRET k (TYPE s3, KEY_ID 'a', SECRET 'b', SCOPE 's3://b'); DROP SECRET k", "CALL rewrite_data_files('t', where := 'i > 3')",
    "SELECT s FROM t FOR SYSTEM_VERSION AS OF 1", "SELECT s FROM t AT (VERSION => 1)", "SELECT s FROM t TABLESAMPLE 10%", "VALUES ('a', 1), ('b', 2)", "SELECT regexp_replace(s, '(a)(b)', '\\2\\1', 'g'), regexp_extract(s, '(?P<n>a)', 'n') FROM t", "CREATE TABLE a (s VARCHAR COLLATE NOCASE); INSERT INTO a VALUES ('X'); SELECT * FROM a WHERE s = 'x'",
]

def accents_text(put):
    asked(put)
    for k, text in enumerate([*documented(), *CHANGES]): put(f'd{k}', text.encode())
    for name in sorted(os.listdir(DOCS)):
        if not name.endswith('.md'): continue
        for k, text in enumerate(re.findall(r'```sql\n(.*?)```', open(os.path.join(DOCS, name), encoding='utf-8').read(), re.S)): put(f'{name[:-3]}-{k}', text.encode())

def accents_run(put, lay):
    sql_run(lambda name, b: name.startswith(('deep-', 'where-', 'long-')) or put(name, b), lay)
    for k, text in enumerate(CHANGES): put(f'c{k}', text.encode())

def answers(put, lay):
    global PLACE, DATA, DELETES
    PLACE, DATA, DELETES = 's3://b/w/t', 's3://b/w/t/data/f', 's3://b/w/t/data/d'
    f = as_parquet(data(300), data_page_size=256, write_batch_size=32, write_page_index=True, row_group_size=100)
    dels = as_parquet(pa.table({'file_path': [f'{DATA}.parquet'] * 3, 'pos': pa.array([1, 4, 7], pa.int64())}, schema=pa.schema([
        pa.field('file_path', pa.string(), False, {'PARQUET:field_id': '2147483546'}), pa.field('pos', pa.int64(), False, {'PARQUET:field_id': '2147483545'})])))
    made = table(put, lambda parts: None, '', {f'{DATA}.parquet': f, f'{DELETES}.parquet': dels}, {}, deletes=[(f'{DELETES}.parquet', 'PARQUET', 3, 1, {})])
    # The first is how a request names a file of the store.
    files = {p.replace('s3://', '/'): b for p, b in made.items()}
    keys = {'s3.endpoint': 'http://store:9000', 's3.access-key-id': 'a', 's3.secret-access-key': 'b', 's3.session-token': 'c', 'client.region': 'us-east-1', 's3.path-style-access': 'true'}
    loaded = json.dumps({'metadata-location': f'{PLACE}/metadata/v1.metadata.json', 'metadata': json.loads(made[f'{PLACE}/metadata/v1.metadata.json']), 'config': keys,
                         'storage-credentials': [{'prefix': 's3://b/w', 'config': keys}]}).encode()
    config = json.dumps({'defaults': {'prefix': ''}, 'overrides': {}, 'endpoints': ['GET /v1/{prefix}/namespaces', 'GET /v1/{prefix}/namespaces/{namespace}/tables/{table}']}).encode()
    keys_of = ''.join(f'<Contents><Key>{p[3:]}</Key><LastModified>2024-01-01T00:00:00.000Z</LastModified><ETag>&quot;v1&quot;</ETag><Size>{len(b)}</Size></Contents>' for p, b in files.items() if '/data/f' in p)
    listed = f'<?xml version="1.0"?><ListBucketResult><Name>b</Name><IsTruncated>false</IsTruncated>{keys_of}</ListBucketResult>'.encode()
    spaces, tables = b'{"namespaces":[["default"]],"next-page-token":null}', b'{"identifiers":[{"namespace":["default"],"name":"t"}]}'
    lay(sorted({**files, '/v1/config': config, '/v1/namespaces/default/tables/t': loaded, '/b/?list': listed, '/v1/namespaces': spaces, '/v1/namespaces/default/tables': tables, '/v1/namespaces/default/views': b'{"identifiers":[]}'}.items()))
    def deed(nth, kind, at=0, by=0): return struct.pack('<BBHB', nth, kind, at, by)
    put('none', b'\0')
    # The first dozens of requests, each with every kind of deed.
    for nth in range(24):
        for kind in range(14):
            for at, by in [(0, 0), (5, 129), (100, 126), (3000, 3)]: put(f'd{nth}-{kind}-{at}', b'\1' + deed(nth, kind, at, by))
    for kind in range(14): put(f'all-{kind}', b'\1' + deed(128, kind, 9, 2))
    for nth, body in enumerate([config, loaded, spaces, tables, listed]):
        for k in range(24): put(f'b{nth}-{k}', b'\1' + deed(k, 15) + body)
    put('raw', b'\1' + deed(1, 15, 0, 1) + b'HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 0-9/10\r\nETag: x\r\nContent-Length: 10\r\n\r\n0123456789')

def catalog(put, lay):
    global PLACE, DATA
    PLACE, DATA = 's3://b/w/t', 's3://b/w/t/data/f'
    made = table(put, lambda parts: None, '', {f'{DATA}.parquet': as_parquet(data())}, {})
    place = f'{PLACE}/metadata/v1.metadata.json'
    keys = {'s3.endpoint': 'http://store:9000', 's3.access-key-id': 'a', 's3.secret-access-key': 'b', 's3.session-token': 'c', 'client.region': 'us-east-1', 's3.path-style-access': 'true'}
    def ends(ms): return {**keys, 's3.session-token-expires-at-ms': str(ms), 'client.refresh-credentials-endpoint': '/v1/keys', 'token': 'x'}
    def loaded(config=keys, given=(keys,), **more): return {'metadata-location': place, 'metadata': json.loads(made[place]), 'config': config, 'storage-credentials': [{'prefix': 's3://b/w', 'config': g} for g in given], **more}
    signer = {'s3.remote-signing-enabled': 'true', 'signer.uri': 'http://store:9000', 'signer.endpoint': '/v1/sign', 's3.endpoint': 'http://store:9000', 'client.region': 'us-east-1'}
    view = {'metadata-location': 's3://b/w/v/v1.json', 'metadata': {'view-uuid': '9c12d441-03fe-4693-9a96-a0705ddf69c1', 'format-version': 1, 'location': 's3://b/w/v', 'current-version-id': 1, 'properties': {'comment': 'é'}, 'version-log': [{'version-id': 1, 'timestamp-ms': 5}],
        'schemas': [{'schema-id': 0, 'type': 'struct', 'fields': [{'id': 1, 'name': 'a', 'required': False, 'type': 'long', 'doc': 'x'}]}],
        'versions': [{'version-id': 1, 'schema-id': 0, 'timestamp-ms': 5, 'summary': {}, 'default-catalog': 'c', 'default-namespace': ['default'], 'representations': [{'type': 'sql', 'sql': 'SELECT l AS a FROM t', 'dialect': 'duckdb'}, {'type': 'sql', 'sql': 'SELECT 1', 'dialect': 'spark'}]}]}}
    answers = {
        '/v1/config': [{'defaults': {}, 'overrides': {}}, {'defaults': {'prefix': 'a b', 'namespace-separator': '%2E', **keys}, 'overrides': {'uri': 'http://store:9000', 'header.X-A': 'b', 'oauth2-server-uri': 'http://store:9000/v1/oauth/tokens', 'token': 'y'},
            'endpoints': ['GET /v1/{prefix}/namespaces', 'HEAD /v1/{prefix}/namespaces/{namespace}/tables/{table}', 'GET /v1/{prefix}/namespaces/{namespace}/views/{view}']}],
        '/v1/oauth/tokens': [{'access_token': 't', 'token_type': 'bearer', 'expires_in': n, 'issued_token_type': 'x'} for n in [3600, 1, 0, -1, '3600', 2 ** 63 - 1, None]] + [{'access_token': 't', 'expires_on': '99999999999'}, {'error': 'invalid_client', 'error_description': 'é'}],
        '/v1/namespaces': [{'namespaces': [['default']]}, {'namespaces': [['default'], ['é', 'b.c'], [''], []], 'next-page-token': 'p 2/é'}],
        '/v1/namespaces/default/tables': [{'identifiers': [{'namespace': ['default'], 'name': 't'}]}, {'identifiers': [{'namespace': ['x', 'é'], 'name': 'a/b"\n'}, {'namespace': [], 'name': ''}], 'next-page-token': ''}],
        '/v1/namespaces/default/views': [{'identifiers': [{'namespace': ['default'], 'name': 'v'}]}],
        '/v1/namespaces/default/tables/t': [loaded(), loaded(ends(1), [ends(1)]), loaded(ends(99999999999999), []), loaded(signer, []), loaded({}, [], **{'remote-signing-config': {'endpoint': '/v1/sign', 'properties': {'a': 'b'}}}), loaded(keys, [{**keys, 's3.access-key-id': ''}, ends(5), keys])],
        '/v1/namespaces/default/views/v': [view], '/v1/keys': [{'storage-credentials': [{'prefix': 's3://b', 'config': ends(99999999999999)}]}, {'storage-credentials': [{'prefix': 's3', 'config': ends(2)}]}],
        '/v1/sign': [{'uri': 'http://store:9000/b/w/t/data/f.parquet?x=1', 'headers': {'Authorization': ['a'], 'x-amz-date': ['b', 'c']}}],
    }
    # As the target counts them.
    paths = sorted(answers)
    def fixture(change): return sorted({**{p.replace('s3://', '/'): b for p, b in made.items()}, **{p: json.dumps(change.get(p, a[0]), ensure_ascii=False).encode() for p, a in answers.items()}}.items())
    # A table whose keys have run out, so that every answer is asked for.
    lay(fixture({'/v1/namespaces/default/tables/t': answers['/v1/namespaces/default/tables/t'][1]}))
    for k, p in enumerate(paths):
        for j, a in enumerate(answers[p]): put(f'{k}-{j}', bytes([k]) + json.dumps(a, ensure_ascii=j % 2 == 0).encode())
    put('none', b'\0{}')

def changes(put, lay):
    global PLACE, DATA
    f, parts, inputs = as_parquet(data()), {'/keep.parquet': b'x', '/w/other/data/x.parquet': b'y'}, {}
    for name, version in [('t', 3), ('u', 2)]:
        PLACE, DATA = f'/w/{name}', f'/w/{name}/data/f'
        pos = as_parquet(pa.table({'file_path': [f'{DATA}.parquet'] * 3, 'pos': pa.array([1, 4, 7], pa.int64())}, schema=pa.schema([
            pa.field('file_path', pa.string(), False, {'PARQUET:field_id': '2147483546'}), pa.field('pos', pa.int64(), False, {'PARQUET:field_id': '2147483545'})])))
        body = b'\xd1\xd3\x39\x64' + roaring([1, 4, 7])
        blob = struct.pack('>I', len(body)) + body + struct.pack('>I', zlib.crc32(body))
        foot = json.dumps({'blobs': [{'type': 'deletion-vector-v1', 'fields': [], 'snapshot-id': -1, 'sequence-number': -1, 'offset': 4, 'length': len(blob), 'properties': {'cardinality': '3', 'referenced-data-file': f'{DATA}.parquet'}}]}).encode()
        names = {f'{DATA}.parquet': f, f'{PLACE}/data/dp.parquet': pos, f'{PLACE}/data/dq.parquet': as_parquet(data().select(['l'])[2:4]), f'{PLACE}/data/dv.puffin': b'PFA1' + blob + b'PFA1' + foot + struct.pack('<II', len(foot), 0) + b'PFA1',
                 **{f'{PLACE}/metadata/{x}': b'' for x in ['m0.avro', 'm1.avro', 'snap.avro', 'v1.metadata.json', 'version-hint.text']}}
        parts.update(names)
        inputs[name] = version, len(blob)
    order = sorted(parts)
    def size(p): return sum((b & 127) << (7 * k) for k, b in enumerate([0xda, 0xdb, 0x80 | order.index(p), 0xdd, 5])) >> 1
    for name, (version, blob) in inputs.items():
        PLACE, DATA = f'/w/{name}', f'/w/{name}/data/f'
        vector = [entry(f'{PLACE}/data/dv.puffin', 'PUFFIN', 3, size(f'{PLACE}/data/dv.puffin'), 1, content_offset=4, content_size_in_bytes=blob, referenced_data_file=f'{DATA}.parquet')]
        drops = [entry(f'{PLACE}/data/dp.parquet', 'PARQUET', 3, size(f'{PLACE}/data/dp.parquet'), 1)] if version == 2 else vector
        drops.append(entry(f'{PLACE}/data/dq.parquet', 'PARQUET', 2, size(f'{PLACE}/data/dq.parquet'), 2, equality_ids=[2]))
        m0, m1 = f'{PLACE}/metadata/m0.avro', f'{PLACE}/metadata/m1.avro'
        old = {'sequence-number': 1, 'snapshot-id': 5, 'timestamp-ms': 1600000000000, 'summary': {'operation': 'append'}, 'manifest-list': f'{PLACE}/metadata/old.avro', 'schema-id': 0}
        meta = json.loads(metadata(version))
        meta.update({'snapshots': meta['snapshots'], 'metadata-log': [{'timestamp-ms': 1600000000000, 'metadata-file': f'{PLACE}/metadata/v0.metadata.json'}]})
        parts.update({m0: manifest([entry(f'{DATA}.parquet', 'PARQUET', 20, size(f'{DATA}.parquet'))]), m1: manifest(drops, content='deletes'), f'{PLACE}/metadata/snap.avro': listed([(m0, size(m0), 0), (m1, size(m1), 1)]),
                      f'{PLACE}/metadata/v1.metadata.json': json.dumps(meta).encode(), f'{PLACE}/metadata/version-hint.text': b'1'})
        away = {**meta, 'snapshots': meta['snapshots'] + [old]}
        parts[f'{PLACE}/more'] = [json.dumps(x).encode() for x in [away, {**meta, 'location': '/w/' + 'ut'[name == 'u']}, {**meta, 'location': '/w'}, {**meta, 'location': f'{PLACE}/../other'}, {**meta, 'properties': {'write.data.path': '/w/other', 'write.metadata.path': '/', 'gc.enabled': 'true'}},
            {**meta, 'metadata-log': [{'timestamp-ms': 1, 'metadata-file': '/keep.parquet'}, {'timestamp-ms': 2, 'metadata-file': f'{PLACE}/metadata/../../other/data/x.parquet'}]}, {**meta, 'statistics': [{'snapshot-id': 1, 'statistics-path': '/keep.parquet', 'file-size-in-bytes': 1, 'file-footer-size-in-bytes': 1, 'blob-metadata': []}]}]]
    more = {p: parts.pop(p) for p in list(parts) if p.endswith('/more')}
    lay(sorted(parts.items()))
    slots = [p for p in sorted(parts) if '/metadata/' in p or '/data/d' in p]
    for k, p in enumerate(slots):
        put(f's{k}', bytes([k]) + parts[p])
        if p.endswith('.json'):
            for j, b in enumerate(more[p.split('/metadata/')[0] + '/more']): put(f's{k}-{j}', bytes([k]) + b)
        # A manifest or a list of them that names files of others, one alone and one beside its own.
        for j, away in enumerate(['/w/other/data/x.parquet', '/keep.parquet', p.split('/metadata/')[0] + '/data/../../other/data/x.parquet']):
            own = p.split('/metadata/')[0] + '/metadata/m0.avro'
            if p.endswith('m0.avro'): put(f's{k}-{j}', bytes([k]) + manifest([entry(away, 'PARQUET', 1, 1), {**entry(away, 'PARQUET', 1, 1), 'status': 2}]))
            if p.endswith('snap.avro'): put(f's{k}-{j}', bytes([k]) + listed([(own, size(own), 0), (away, 1, 0)]))

def commits(put):
    def ask(ops, *deeds, folder=0): return bytes([len(deeds), len(ops) + folder * 133]) + bytes(ops) + b''.join(struct.pack('<BBHB', *d) for d in deeds)
    # Two sessions, one after the other, on the first table.
    for folder in [0, 1]:
        for op in range(8):
            ops, name = [op, op | 16, 0], f'{"fc"[1 - folder]}{op}'
            put(name, ask(ops, folder=folder))
            for nth in range(18):
                for kind, at, by in [(0, 0, 0), (2, 0, 1), (2, 6, 1), (6, 0, 0), (7, 0, 0), (14, 0, 0), (14, 6, 0), (14, 7, 0), (15, 0, 0), (16, 1, 0), (16, 900, 0), (16, 60000, 0), (17, 0, 0), (18, 0, 0), (19, 0, 0), (20, 0, 0)]:
                    put(f'{name}-{nth}-{kind}-{at}', ask(ops, (nth, kind, at, by), folder=folder))
        put(f'all{folder}', ask([0, 1, 2, 3, 7, 24], folder=folder))
        for kind in [0, 2, 14, 15, 16, 17, 18, 20]: put(f'all{folder}-{kind}', ask([0, 17, 2, 19, 6], (128, kind, 0, 1), folder=folder))

def csv(put):
    for k, b in enumerate(['a,l,s\n1,2,x\n3,,"y ""z"""\n', 'a;b\n1.5;2024-01-01\n2;2024-02-30\n', 'a|b|c\r\n1|t|2024-01-01 10:00:00\r\n', '1\t2\n3\t4\n', "'a','b'\n'1','x''y'\n", '\ufeffa,b\n1,é\n', '# note\na,b\n1,2,3\n4\n', 'a\n"open\n', 'a,b\n1e5,-0x1\n\\N,NULL\n', '"a\nb",c\n1,2\n' * 3]):
        put(f'c{k}', b.encode())

def json_(put):
    for k, b in enumerate(['{"a": 1, "l": 2, "s": "x"}\n{"a": null, "l": [1, {"b": 2.5}], "s": "\\u00e9\\ud83d\\ude00"}\n', '[{"a": 1}, {"a": "2024-01-01"}]', '{"a": {"b": {"c": [[], [null, true]]}}}', '1\n"x"\nnull\n[1, 2, 3]', '{"a": 1e308, "a": 18446744073709551615, "": -0.0}',
                          '{"t": "2024-01-01 10:00:00", "d": "2024-01-01", "u": "7ce3b1db-13b8-49b8-85b7-6ae607c09d87"}', '{"a": ' * 20 + '1' + '}' * 20]): put(f'j{k}', b.encode())

def copies(put):
    for make in [parquet, csv, json_]: make(put)

def arrow(put):
    def write(name, t, **how):
        out = pa.BufferOutputStream()
        with pa.ipc.new_stream(out, t.schema, options=pa.ipc.IpcWriteOptions(**how)) as w: w.write_table(t)
        put(name, out.getvalue().to_pybytes())
    all = {**rows(1), **nested(1)}
    for c, a in all.items(): write(c, pa.table({c: a}))
    for k in ['lz4', 'zstd']: write(k, pa.table({c: rows(1)[c] for c in 'ls'}), compression=k)
    write('dict', pa.table({'s': pa.array(['x']).dictionary_encode()}))

NEXT = b'\n~~next~~\n'
# What the client of the target `postgres` always chooses.
SCRAM_NONCE = b'4iCoOXsdza9ueJ5qobll9E/s'

def adbc(put):
    """What a server says to the driver: about itself, a result, its catalog, two schemas and a transaction. Bodies alone, or whole answers."""
    def stream(t, size=None, **how):
        out = pa.BufferOutputStream()
        with pa.ipc.new_stream(out, t.schema, options=pa.ipc.IpcWriteOptions(**how)) as w: w.write_table(t, max_chunksize=size)
        return out.getvalue().to_pybytes()
    about = json.dumps({'name': 'iceblood', 'version': '1', 'protocol': 1, 'max_streams': 4, 'parameters': True, 'transactions': True}).encode()
    small = stream(pa.table({'a': [1]}))
    rest = [b'{"namespaces":[["a"]]}', b'{"namespaces":[["a","b"]]}', b'{"namespaces":[]}', b'{"tables":[["t"]]}', b'{"tables":[["a","t"]]}', small, small, b'{"id":"x1"}', b'{}']
    def whole(name, *results, streams=1, step=0, how=1):
        def head(b, extra=b''):
            if not step: return b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\n%s\r\n' % (len(b), extra) + b
            return b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n%s\r\n' % extra + b''.join(b'%x\r\n%s\r\n' % (len(b[i:i + step]), b[i:i + step]) for i in range(0, len(b), step)) + b'0\r\n\r\n'
        kind = b'Content-Type: application/vnd.apache.arrow.stream\r\nIceblood-Streams: %d\r\nIceblood-Rows: 5\r\n' % streams
        put(name, bytes([how]) + NEXT.join([head(about)] + [head(r, kind) for r in results] + [head(r) for r in rest]))
    def bodies(name, result): put(name, b'\x80' + NEXT.join([about, result] + rest))
    wide = {k: v for k, v in rows(5).items() if k != 'h'}
    key = pa.array(['x', None, 'yy', 'x', 'z']).dictionary_encode()
    more = {**wide, **nested(5), 'bigs': wide['s'].cast(pa.large_string()), 'bigl': nested(5)['a'].cast(pa.large_list(pa.int64())), 'fixed': pa.array([[1, 2], None, [3, 4], [5, None], [6, 7]], pa.list_(pa.int64(), 2)),
            'key': key, 'keys': pa.ListArray.from_arrays([0, 2, 2, 3, 4, 5], key), 'keyed': pa.StructArray.from_arrays([key, wide['i']], ['a', 'b']), 'none': pa.nulls(5)}
    for c, a in more.items():
        for codec in [None, 'lz4', 'zstd']: bodies(f'{c}-{codec}', stream(pa.table({c: a}), compression=codec))
    all = pa.table({k: more[k] for k in ['l', 's', 'key', 'a']})
    whole('two-batches', stream(all, 2))
    whole('chunks', stream(all, 2), step=100, how=50)
    whole('three-streams', *[stream(all.slice(k, 2), 1) for k in range(3)], streams=3, step=1000)
    put('refused', b'\1' + NEXT.join([b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n' % len(about) + about, b'HTTP/1.1 400 X\r\nConnection: close\r\n\r\n{"error":{"message":"no","sqlstate":"42000"}}']))

def plains():
    """Bytes as columns have them, long enough for the fast paths of decompressors."""
    for n in [5, 60, 300, 2000]:
        yield b''.join(struct.pack('<q', k * k) for k in range(n // 8 + 1))
        yield b''.join(struct.pack('<i', k // 5) for k in range(n // 4))
        yield b''.join(b'%d-%x,' % (k % 7, k * 7919 % 256) for k in range(n // 5))
        yield b''.join(hashlib.sha256(bytes([k])).digest() for k in range(n // 32 + 1))
        yield b'x' * n
        for period in [2, 3, 7, 15, 16, 17, 31, 33, 63]: yield (bytes(range(period)) * n)[:n]

def snappy(put):
    codec = pa.Codec('snappy')
    for k, b in enumerate(plains()):
        packed = codec.compress(b, asbytes=True)
        put(f's{k}', b'\0\0' + packed[next(i for i, x in enumerate(packed) if x < 128) + 1:])
    # Elements that no compressor writes: every offset from 1 to 70 with every kind of copy, and literals with 1 to 4 bytes of length.
    for k in range(1, 71):
        body = bytes([59 << 2]) + bytes(range(60)) + bytes([9 << 2]) + bytes(10) + struct.pack('<BBBHBI', 1 | (k % 8) << 2, k, 2 | (k % 64) << 2, k, 3 | 63 << 2, k)
        put(f'e{k}', b'\0\0' + body * 3 + bytes([20 << 2]) + bytes(21))
    for n in [1, 2, 3, 4]: put(f'l{n}', b'\0\0' + bytes([59 + n << 2]) + (99).to_bytes(n, 'little') + bytes(100) + b'\xfe\x01\x00' * 40)

def lz4(put):
    codec = pa.Codec('lz4_raw')
    for k, b in enumerate(plains()): put(f's{k}', b'\0\0' + codec.compress(b, asbytes=True))

def zstd(put):
    for k, b in enumerate(plains()):
        for level in [1, 3, 19]: put(f's{k}-{level}', b'\0\0' + pa.Codec('zstd', level).compress(b, asbytes=True))

def lakes(into):
    """DuckLake catalogs that DuckDB writes to directory `into`: rows in files and in the catalog, deletes, partitions, a table whose columns
    changed, and one in another schema. Gives each one's file and those of its data, by their paths in the target."""
    import duckdb, sqlite3
    files, catalogs = [], {}
    for name, version, how in [('files', '1.0', 'DATA_INLINING_ROW_LIMIT 0'), ('inlined', '1.1', 'DATA_INLINING_ROW_LIMIT 20'), ('both', '1.1', 'DATA_INLINING_ROW_LIMIT 5')]:
        db = duckdb.connect()
        at, data = f'{into}/{name}.sqlite', f'{into}/{name}'
        db.sql(f"INSTALL ducklake; INSTALL sqlite; ATTACH 'ducklake:sqlite:{at}' AS lake (DATA_PATH '{data}', DUCKLAKE_VERSION '{version}', {how})")
        db.sql('CREATE TABLE lake.t (id INTEGER, s VARCHAR, l BIGINT, d DATE, b BOOLEAN, x BLOB, m DECIMAL(9, 2), z TIMESTAMPTZ, a INTEGER[], r STRUCT(k INTEGER, v VARCHAR))')
        row = "i, 'row ' || i, i * 1000003, DATE '2024-01-01' + i::INTEGER, i % 2 = 0, 'ab'::BLOB, i / 4, '2024-01-01 00:00:00+00'::TIMESTAMPTZ + i * INTERVAL 1 HOUR, [i, NULL], {k: i, v: 'x'}"
        db.sql(f'INSERT INTO lake.t SELECT {row} FROM range(4) q(i)')
        db.sql(f'INSERT INTO lake.t SELECT {row} FROM range(4, 16) q(i)')
        db.sql('DELETE FROM lake.t WHERE id % 5 = 3')
        db.sql('ALTER TABLE lake.t ADD COLUMN n INTEGER DEFAULT 7')
        db.sql('ALTER TABLE lake.t RENAME COLUMN l TO big')
        db.sql("CREATE SCHEMA lake.other; CREATE TABLE lake.other.u (id INTEGER, v DOUBLE)")
        if name != 'inlined': db.sql('ALTER TABLE lake.other.u SET PARTITIONED BY (id)')
        db.sql('INSERT INTO lake.other.u SELECT i % 2, i / 3 FROM range(8) q(i)')
        db.sql('CREATE VIEW lake.v AS SELECT id + 1 AS k, s FROM lake.t WHERE id > 2')
        if name == 'both': db.sql("DELETE FROM lake.t WHERE id = 6; UPDATE lake.t SET s = NULL WHERE id = 1")
        db.close()
        lite = sqlite3.connect(at)
        lite.execute("UPDATE ducklake_metadata SET value = ? WHERE key = 'data_path'", (f'/w/{name}/',))
        # Their own names are other ones in each run.
        for kind in ['data', 'delete']:
            for k, path in lite.execute(f'SELECT {kind}_file_id, path FROM ducklake_{kind}_file').fetchall():
                new = os.path.join(os.path.dirname(path), f'{kind}-{k}.parquet')
                d = next(d for d in [data + '/main/t', data + '/other/u'] if os.path.exists(os.path.join(d, path)))
                os.rename(os.path.join(d, path), os.path.join(d, new))
                lite.execute(f'UPDATE ducklake_{kind}_file SET path = ? WHERE {kind}_file_id = ?', (new, k))
        lite.commit()
        lite.execute('PRAGMA page_size = 512')
        lite.execute('VACUUM')
        lite.close()
        catalogs[name] = at
        for d, _, names in sorted(os.walk(data)): files += [(f'/w/{name}/{os.path.relpath(os.path.join(d, f), data)}', open(os.path.join(d, f), 'rb').read()) for f in sorted(names)]
    return catalogs, files

def ducklake(put, lay):
    import sqlite3, tempfile
    with tempfile.TemporaryDirectory() as into:
        catalogs, files = lakes(into)
        lay(files)
        for name, at in catalogs.items():
            put(name, open(at, 'rb').read())
            # The rest is what a log says.
            lite = sqlite3.connect(at)
            lite.execute('PRAGMA journal_mode = WAL')
            lite.execute('PRAGMA wal_autocheckpoint = 0')
            for q in ["UPDATE ducklake_schema SET schema_name = 'another' WHERE schema_name = 'other'", 'DELETE FROM ducklake_file_column_stats']:
                lite.execute(q)
                lite.commit()
                put(f'{name}-log-{len(q)}', open(at, 'rb').read() + NEXT + open(at + '-wal', 'rb').read())
            lite.close()

def told(at):
    """The tables of the catalog in the SQLite file `at` as the target's text."""
    import sqlite3
    def shown(v): return '\\N' if v is None else '\\x' + v.hex() if isinstance(v, bytes) else str(v)
    lite, out = sqlite3.connect(at), []
    for t, in lite.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall():
        q = lite.execute(f'SELECT * FROM "{t}"')
        all = q.fetchall()
        out += [f'={t}', '\t'.join(c[0] + (':17' if any(isinstance(r[k], bytes) for r in all) else '') for k, c in enumerate(q.description))]
        out += ['\t'.join(shown(v) for v in r) for r in all]
    lite.close()
    return '\n'.join(out).encode()

def ducklake_rows(put, lay):
    import tempfile
    with tempfile.TemporaryDirectory() as into:
        catalogs, files = lakes(into)
        lay(files)
        for name, at in catalogs.items(): put(name, told(at))

def mysql_rows(put, lay): ducklake_rows(put, lay)

def encrypted(put, lay):
    """A lake whose files DuckDB encrypts, in the parts that have a nonce and a tag of their own. The target encrypts them again, all with one key."""
    import duckdb, sqlite3, tempfile
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    KEY = b'0123456789abcdef'
    def parts(b, key):
        """Whether each part is encrypted, and its text."""
        size = struct.unpack('<I', b[-8:-4])[0]
        at, end, out = 4, len(b) - 8 - size, [(False, b[:4])]
        def opened(at):
            n = struct.unpack('<I', b[at:at + 4])[0]
            return at + 4 + n, AESGCM(key).decrypt(b[at + 4:at + 16], b[at + 16:at + 4 + n], b'')
        while at < end:
            at, text = opened(at)
            out.append((True, text))
        about = b[end:end + 5]
        assert about == b'\x1c\x1c\0\0\0'
        at, text = opened(end + 5)
        assert at == len(b) - 8
        return out + [(False, about), (True, text)]
    def sealed(all):
        out = []
        for k, (secret, text) in enumerate(all):
            nonce = bytes([k % 256]) + bytes(11)
            out.append(struct.pack('<I', len(text) + 28) + nonce + AESGCM(KEY).encrypt(nonce, text, b'') if secret else text)
        size = len(out[-1]) + len(out[-2])
        return b''.join(out) + struct.pack('<I', size) + b'PARE', size
    with tempfile.TemporaryDirectory() as into:
        at, data = into + '/c.sqlite', into + '/d'
        db = duckdb.connect()
        db.sql(f"INSTALL ducklake; INSTALL sqlite; ATTACH 'ducklake:sqlite:{at}' AS lake (DATA_PATH '{data}', ENCRYPTED, DATA_INLINING_ROW_LIMIT 0)")
        db.sql('CREATE TABLE lake.t (id INTEGER, s VARCHAR, l BIGINT, a INTEGER[]); CREATE SCHEMA lake.other; CREATE TABLE lake.other.u (id INTEGER, v DOUBLE)')
        for k, (codec, version) in enumerate([('uncompressed', 1), ('snappy', 2), ('zstd', 1), ('uncompressed', 2)]):
            db.sql(f"CALL lake.set_option('parquet_compression', '{codec}')")
            db.sql(f"CALL lake.set_option('parquet_version', '{version}')")
            text = "'row ' || i % 3" if k % 2 else "'row ' || i"
            db.sql(f"INSERT INTO lake.t SELECT i, {text}, CASE WHEN i % 4 > 0 THEN i * 1000003 END, [i, NULL] FROM range({k * 12}, {k * 12 + 12}) q(i)")
        db.sql('INSERT INTO lake.other.u SELECT i % 2, i / 3 FROM range(8) q(i)')
        db.sql('DELETE FROM lake.t WHERE id % 5 = 3')
        db.close()
        lite = sqlite3.connect(at)
        lite.execute("UPDATE ducklake_metadata SET value = '/w/' WHERE key = 'data_path'")
        files = []
        for kind in ['data', 'delete']:
            for k, path, table, key in lite.execute(f'SELECT {kind}_file_id, path, table_id, encryption_key FROM ducklake_{kind}_file ORDER BY 1').fetchall():
                place = next(d for d in ['main/t', 'other/u'] if os.path.exists(f'{data}/{d}/{path}'))
                all = parts(open(f'{data}/{place}/{path}', 'rb').read(), base64.b64decode(key))
                b, size = sealed(all)
                n = len(files) + 1
                files.append((f'/w/{place}/{kind}-{k}.parquet', b))
                put(f'{kind}-{k}', bytes([n - 1]) + NEXT.join((b's' if secret else b'r') + text for secret, text in all))
                lite.execute(f'UPDATE ducklake_{kind}_file SET path = ?, encryption_key = ?, file_size_bytes = ?, footer_size = ? WHERE {kind}_file_id = ?', (f'{kind}-{k}.parquet', base64.b64encode(KEY).decode(), f'@size{n}@', f'@footer{n}@', k))
        lite.commit()
        lite.close()
        lay([('catalog', told(at))] + files)

def duckdb(put, lay):
    """Catalogs in DuckDB's own files, small blocks, with tables of every type and codec beside them, since all tables of a file are read. The
    logs are of changes after the last checkpoint."""
    import duckdb, shutil, tempfile
    kinds = ("i::INTEGER i, (i * 1000003)::BIGINT b, (i % 7)::HUGEINT h, (i % 9)::UTINYINT t, i / 7::DOUBLE d, (i / 4)::FLOAT f, 'row ' || (i % 50) || repeat('q', (i % 30)::INTEGER) s, "
             "CASE WHEN i % 3 = 0 THEN NULL ELSE i END n, [i, NULL, i + 1] l, {'a': i, 'b': 'v' || i} r, MAP {i: 'm'} m, i % 2 = 0 y, (i / 8)::DECIMAL(9, 3) c, (i / 8)::DECIMAL(30, 3) e, "
             "DATE '2024-01-01' + i::INTEGER da, TIMESTAMP '2024-01-01' + i * INTERVAL 1 SECOND ts, 'ab'::BLOB x, [i, 2]::INTEGER[2] ar, i * INTERVAL 1 DAY iv, md5(i::VARCHAR)::UUID u")
    rare = ("{'k': [i, 2], 'n': NULL, 'd': 1.5::DECIMAL(4, 1), 't': TIMESTAMP '2024-01-01', 'b': 'ab'::BLOB}::VARIANT va, make_timestamp(i)::TIMESTAMP_S tss, make_timestamp(i)::TIMESTAMP_MS tsm, make_timestamp(i)::TIMESTAMP_NS tsn, "
            "'2024-01-01 00:00:00+00'::TIMESTAMPTZ tz, '10:00:00+01'::TIMETZ tt, '10:00:00'::TIME ti, '101'::BIT bi, i::BIGNUM bg, i::UHUGEINT uh, i::UBIGINT ub, i::USMALLINT us, i::UINTEGER ui, i::TINYINT ti1, i::SMALLINT si, [[i], NULL, []] ll, NULL::INTEGER nu")
    with tempfile.TemporaryDirectory() as into:
        files, number = [], 0
        def lake(name, how, then):
            nonlocal number
            at, data = f'{into}/{name}.ducklake', f'{into}/{name}'
            db = duckdb.connect()
            db.sql(f"INSTALL ducklake; ATTACH '{at}' AS f (BLOCK_SIZE 16384); CREATE TABLE f.gone (i INTEGER); DROP TABLE f.gone; DETACH f")
            db.sql(f"ATTACH 'ducklake:{at}' AS lake (DATA_PATH '{data}', {how})")
            db.sql('CREATE TABLE lake.t (id INTEGER, s VARCHAR, big BIGINT, r STRUCT(k INTEGER, v VARCHAR))')
            db.sql("INSERT INTO lake.t SELECT i, 'row ' || i, i * 1000003, {k: i, v: 'x'} FROM range(16) q(i)")
            db.sql("INSERT INTO lake.t VALUES (20, 'late', NULL, NULL), (21, NULL, 4, {k: 1, v: NULL}); DELETE FROM lake.t WHERE id % 5 = 3")
            db.sql('CREATE SCHEMA lake.other; CREATE TABLE lake.other.u (id INTEGER, v DOUBLE); INSERT INTO lake.other.u SELECT i % 2, i / 3 FROM range(8) q(i)')
            db.sql(f"DETACH lake; ATTACH '{at}' AS f; SET checkpoint_threshold = '1TB'; PRAGMA disable_checkpoint_on_shutdown")
            for kind in ['data', 'delete']:
                for k, path in db.sql(f'SELECT {kind}_file_id, path FROM f.ducklake_{kind}_file').fetchall():
                    new = os.path.join(os.path.dirname(path), f'{kind}-{k}.parquet')
                    d = next(d for d in [data + '/main/t', data + '/other/u'] if os.path.exists(os.path.join(d, path)))
                    os.rename(os.path.join(d, path), os.path.join(d, new))
                    db.sql(f"UPDATE f.ducklake_{kind}_file SET path = '{new}' WHERE {kind}_file_id = {k}")
            db.sql(f"UPDATE f.ducklake_metadata SET value = '/w/{name}/' WHERE key = 'data_path'")
            then(db)
            db.sql('CHECKPOINT f')
            files.append((f'/w/{number}.db', open(at, 'rb').read()))
            put(name, bytes([number]))
            for k, change in enumerate(LOGGED if number < 2 else []):
                db.sql(change)
                log = open(at + '.wal', 'rb').read()
                put(f'{name}-log-{k}', bytes([number]) + b''.join(NEXT + p for p in entries(log)))
            db.close()
            for d, _, names in sorted(os.walk(data)): files.extend((f'/w/{name}/{os.path.relpath(os.path.join(d, f), data)}', open(os.path.join(d, f), 'rb').read()) for f in sorted(names))
            number += 1
        lake('files', 'DATA_INLINING_ROW_LIMIT 0', lambda db: None)
        lake('inlined', 'DATA_INLINING_ROW_LIMIT 20', lambda db: db.sql('DELETE FROM f.ducklake_file_column_stats WHERE column_id = 1'))
        for codec in ['uncompressed', 'rle', 'bitpacking', 'dictionary', 'fsst', 'dict_fsst', 'zstd', 'alp', 'alprd', 'roaring', 'auto']:
            def fill(db):
                db.sql(f"PRAGMA force_compression = '{codec}'")
                db.sql(f"CREATE TABLE f.kinds AS SELECT {kinds} FROM range({3000 if codec in ('auto', 'roaring') else 300}) q(i)")
                db.sql("CREATE TABLE f.long AS SELECT repeat('long', 9000 * i::INTEGER) s FROM range(3) q(i); DELETE FROM f.kinds WHERE i % 11 = 3")
                if codec == 'auto': db.sql(f"CREATE TABLE f.rare AS SELECT {rare} FROM range(40) q(i)")
            lake(codec, 'DATA_INLINING_ROW_LIMIT 3', fill)
        lay(files)

# Changes that DuckDB's log has every kind of entry for.
LOGGED = ["UPDATE f.ducklake_schema SET schema_name = 'another' WHERE schema_name = 'other'", 'DELETE FROM f.ducklake_file_column_stats WHERE column_id = 2',
          "CREATE TABLE f.fresh (i INTEGER, s VARCHAR, l INTEGER[], r STRUCT(a INTEGER, b VARCHAR[]), m MAP(INTEGER, VARCHAR), a INTEGER[2], d DECIMAL(20, 2), x BLOB, v VARIANT); "
          "INSERT INTO f.fresh SELECT i, 's' || i, [i, NULL], {a: i, b: ['q']}, MAP {i: 'm'}, [i, 1], i, 'ab', {'k': [i]}::VARIANT FROM range(5) q(i); INSERT INTO f.fresh (i) VALUES (NULL)",
          'DROP TABLE f.fresh; CREATE TABLE f.fresh AS SELECT i, i % 3 = 0 AS y FROM range(3000) q(i); BEGIN; DELETE FROM f.fresh WHERE i = 4; UPDATE f.fresh SET y = NULL WHERE i = 5; COMMIT']

def entries(log):
    """The parts of a DuckDB log: its start and what is in each frame, or the rest of one without frames."""
    at = log.index(b'\xff\xff') + 2
    parts = [log[:at]]
    if log[5] == 1: return parts + [log[at:]]
    while at + 16 <= len(log):
        n = int.from_bytes(log[at:at + 8], 'little')
        parts.append(log[at + 16:at + 16 + n])
        at += 16 + n
    return parts

def postgres(put):
    def msg(kind, body=b''): return kind + struct.pack('>I', len(body) + 4) + body
    def auth(kind, body=b''): return msg(b'R', struct.pack('>I', kind) + body)
    ready = msg(b'Z', b'I')
    known = msg(b'S', b'server_version\0' + b'16.1\0') + msg(b'K', bytes(8)) + ready
    def table(names, *rows):
        return (msg(b'T', struct.pack('>H', len(names)) + b''.join(n + b'\0' + struct.pack('>IHIhiH', 0, 0, t, -1, -1, 0) for n, t in names))
                + b''.join(msg(b'D', struct.pack('>H', len(r)) + b''.join(b'\xff' * 4 if v is None else struct.pack('>I', len(v)) + v for v in r)) for r in rows) + msg(b'C', b'SELECT %d\0' % len(rows)))
    one = table([(b'a', 23), (b'b', 25)], [b'1', None], [b'2', 'é'.encode()]) + ready
    two = msg(b'N', b'SNOTICE\0Mhm\0\0') + table([(b'x', 17)], [b'\\x00ff']) + msg(b'I') + table([]) + ready
    begun = msg(b'C', b'BEGIN\0') + msg(b'Z', b'T')
    wrong = msg(b'E', b'SERROR\0VERROR\0C42P01\0Mno\0\0') + msg(b'Z', b'E')
    trust = auth(0) + known
    for k, step in enumerate([0, 1, 7]):
        put(f'trust-{step}', bytes([step]) + NEXT.join([b'N', trust, one, two, begun]))
        put(f'password-{step}', bytes([128 + step]) + NEXT.join([auth(3), trust, one, wrong, begun]))
        put(f'md5-{step}', bytes([128 + step]) + NEXT.join([auth(5, b'salt'), trust, wrong, two, begun]))
    put('refused', b'\x80' + msg(b'E', b'SFATAL\0C28P01\0Mwrong\0\0'))
    put('tls', b'\0S' + NEXT + bytes(40))
    offer = auth(10, b'SCRAM-SHA-256-PLUS\0SCRAM-SHA-256\0\0')
    salt, rounds, nonce = b'salty', 2, SCRAM_NONCE + b'more'
    first = b'r=' + nonce + b',s=' + base64.b64encode(salt) + b',i=%d' % rounds
    key = hmac.digest(hashlib.pbkdf2_hmac('sha256', b'p', salt, rounds), b'Server Key', 'sha256')
    said = b','.join([b'n=,r=' + SCRAM_NONCE, first, b'c=biws,r=' + nonce])
    put('scram', b'\x80' + NEXT.join([offer, auth(11, first), auth(12, b'v=' + base64.b64encode(hmac.digest(key, said, 'sha256'))) + trust, one, two, begun]))

PACKET = b'<~>'

def mysql(put):
    def counted(b): return (bytes([len(b)]) if len(b) < 251 else b'\xfc' + struct.pack('<H', len(b))) + b
    def greet(plugin, caps=0x81fff7ff): return (b'\x0a8.4.0\0' + struct.pack('<I', 7) + b'abcdefgh\0' + struct.pack('<HBHH', caps & 0xffff, 45, 2, caps >> 16) + b'\x15' + bytes(10) + b'ijklmnopqrst\0' + plugin + b'\0')
    def done(kind=0, status=2): return bytes([kind, 0, 0]) + struct.pack('<HH', status, 0)
    def column(name, kind=0xfd, charset=45): return counted(b'def') + b'\0\0\0' + counted(name) + b'\0\x0c' + struct.pack('<HIBHBH', charset, 255, kind, 0, 0, 0)
    def table(names, *rows, status=2, old=False):
        end = b'\xfe\0\0' + struct.pack('<H', status) if old else done(0xfe, status)
        return [bytes([len(names)])] + [column(*n) for n in names] + ([end] if old else []) + [b''.join(b'\xfb' if v is None else counted(v) for v in r) for r in rows] + [end]
    def raw(packets, first): return b''.join(struct.pack('<I', len(p))[:3] + bytes([(first + i) % 256]) + p for i, p in enumerate(packets))
    def lay(name, how, steps, login=1):
        # The numbers go on through the login and begin again with each statement.
        put(name, bytes([how | 64]) + NEXT.join(PACKET.join(s) for s in steps))
        at, out = 0, []
        for k, s in enumerate(steps):
            out.append(raw(s, at if k <= login else 1))
            at += len(s) + 1
        put(name + '-raw', bytes([how]) + NEXT.join(out))
    wrong = [b'\xff\x7a\x04#42S02no such table']
    for old in [False, True]:
        caps = 0x80fff7ff if old else 0x81fff7ff
        one = table([(b'a', 3, 63), (b'b',)], [b'1', None], [b'2', 'é'.encode() * 200], old=old)
        two = table([(b'x', 0xfc, 63)], [b'\0\xff'], status=10, old=old) + table([(b'f', 5, 63), (b'g', 4, 63)], [b'1.5', b'-2e3'], old=old)
        begun = [done(0, 3)]
        n = '-eof' if old else ''
        for step in [0, 1, 7]: lay(f'native-{step}{n}', 128 + step, [[greet(b'mysql_native_password', caps)], [done()], one, two, begun])
        lay('fast' + n, 128, [[greet(b'caching_sha2_password', caps)], [b'\x01\x03', done()], one, wrong, begun])
        lay('switched' + n, 128, [[greet(b'caching_sha2_password', caps)], [b'\xfemysql_native_password\0' + b'S' * 20 + b'\0'], [done()], one, two, begun], 2)
        lay('open' + n, 128, [[greet(b'mysql_clear_password', caps)], [done()], [done(0, 10)] + one, two, begun])
        lay('none' + n, 0, [[greet(b'mysql_native_password', caps & ~0x800)], [done()], one, two, begun])
    lay('full', 128, [[greet(b'caching_sha2_password')], [b'\x01\x04']])
    lay('refused', 128, [[greet(b'mysql_native_password')], [b'\xff\x15\x04#28000Access denied']])
    lay('at-once', 128, [[b'\xff\x10\x04Too many connections']])
    lay('tls', 0, [[greet(b'mysql_native_password')], [bytes(40)]])

def geo(put, lay):
    def point(x, y): return struct.pack('<BIdd', 1, 1, x, y)
    n = 12
    side = lambda k: pa.array([float(i + k) for i in range(n)], pa.float32())
    box = pa.StructArray.from_arrays([side(0), side(0), side(1), side(1)], ['xmin', 'ymin', 'xmax', 'ymax'])
    t = pa.table({'i': range(n), 'g': pa.array([point(i, i) for i in range(n)], pa.binary()), 'h': pa.array([None if i % 5 == 1 else point(i * 2, 1) for i in range(n)], pa.binary()), 'bbox': box, 'xmin': side(0)})
    sink = pa.BufferOutputStream()
    with pq.ParquetWriter(sink, t.schema, compression='none', store_schema=False) as w:
        w.add_key_value_metadata({'geo': ' ' * 1500})
        w.write_table(t, row_group_size=4)
    lay([('/w/g.parquet', sink.getvalue().to_pybytes())])
    cover = {'bbox': {k: ['bbox', k] for k in ['xmin', 'ymin', 'xmax', 'ymax']}}
    g = {'encoding': 'WKB', 'geometry_types': ['Point']}
    for k, (columns, version) in enumerate([({'g': g}, '1.0.0'), ({'g': {**g, 'bbox': [0, 0, 11, 11], 'covering': cover}, 'h': {**g, 'bbox': [0, 1, 0, 22, 1, 0]}}, '1.1.0'),
                                            ({'g': {**g, 'crs': None, 'covering': cover, 'edges': 'spherical'}}, '1.1.0'), ({'h': {**g, 'crs': {'id': {'authority': 'EPSG', 'code': 4326}}, 'geometry_types': []}}, '1.1.0'),
                                            ({'g': {**g, 'encoding': 'point'}}, '2.0.0'), ({'g': {**g, 'bbox': [170, 0, -170, 11]}}, '1.1.0')]):
        put(f'g{k}', json.dumps({'version': version, 'primary_column': 'g', 'columns': columns}).encode())

def collation(put):
    texts = 'co-op\ncoop\nCo Op\nÅngström\nangstrom\nza\u030ab\nczech\nChléb\nñandú\nij\nIJ\n갂각\nก็เ\n漢字かなカナ\nが\nか\u3099\nA\u0301\u0323\n1.5 €\n\U0001f600\n\u0378\n\nlljj'
    tags = ['sv', 'en-u-ka-shifted', 'de-u-co-phonebk', 'und-u-ks-level1-kc-true', 'da-u-kf-upper', 'fr-CA-u-kb-true', 'zh-u-co-stroke', 'ja', 'en-u-kn-true', 'th-u-ks-level4-ka-shifted', 'ru-u-kr-latn-cyrl-digit', 'und-u-ks-identic-kk-true', 'sr-Latn', 'es-u-co-trad', 'no-tag-']
    for k, x in enumerate(tags + [f'#{n}' for n in range(0, 141, 7)]): put(f't{k}', f'{x}\n{texts}'.encode())

def http(put):
    head = 'Host: localhost\r\nUser-Agent: x\r\n'
    for k, b in enumerate([f'POST /v1/query?streams=4 HTTP/1.1\r\n{head}Content-Length: 8\r\nAccept-Encoding: zstd, lz4;q=0.5\r\nAuthorization: Bearer abc\r\n\r\nSELECT 1', f'GET /v1/health HTTP/1.1\r\n{head}\r\n', f'DELETE /v1/query/%61bc HTTP/1.0\r\n{head}Connection: close\r\n\r\n',
                          f'POST /v1/query HTTP/1.1\r\n{head}Expect: 100-continue\r\nTransfer-Encoding: chunked\r\ntraceparent: 00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01\r\nOrigin: http://a.b\r\n\r\n']): put(f'h{k}', b.encode())

def quoted_in(path):
    """The string literals of a file in Blood."""
    with open(os.path.join(ROOT, path)) as f: text = re.sub(r'\\u\{(\w+)\}', lambda m: chr(int(m[1], 16)), re.sub(r'\\[$0]', '', f.read()))
    return [json.loads(x, strict=False) for x in re.findall(r'"(?:[^"\\\n]|\\[^x])*"', text)]

def mcp(put):
    version = {'io.modelcontextprotocol/protocolVersion': '2026-07-28'}
    meta = {'_meta': {**version, 'io.modelcontextprotocol/clientCapabilities': {'extensions': {'io.modelcontextprotocol/tasks': {}}}, 'progressToken': 7, 'traceparent': '00-1'}}
    def ask(method, more={}, id=1, meta=meta): return json.dumps({'jsonrpc': '2.0', 'id': id, 'method': method, 'params': {**meta, **more}}).encode()
    call = {'name': 'query', 'arguments': {'sql': 'x', 'n': 9, 'on': True, 'cells': [1, 'a'], 'edits': [{'op': 'move', 'edits': []}], 'free': {'any': [None]}}}
    begin = ask('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'a'}}, meta={})
    all = {m: ask(m) for m in ['tools/list', 'resources/list', 'resources/templates/list', 'skills/list', 'server/discover', 'ping', 'nope']}
    all |= {'call': ask('tools/call', call, 'a"b'), 'read': ask('resources/read', {'uri': 'skill://shop-sql/SKILL.md'}), 'table': ask('resources/read', {'uri': 'iceblood://table/a%20b'}), 'skill': ask('skills/get', {'uri': 'skill://shop-sql/SKILL.md'}),
            'listen': ask('subscriptions/listen', {'notifications': {'taskIds': ['t2', 't2', 't3']}}), 'cursor': ask('tools/list', {'cursor': 'x'}), 'batch': b'[' + begin + b']', 'answer': b'{"jsonrpc":"2.0","id":1,"result":{}}'}
    for k, b in all.items(): put(k.replace('/', '-'), b)
    put('session', b'\n'.join([begin, b'{"jsonrpc":"2.0","method":"notifications/initialized"}', ask('tools/list', meta={}), ask('tools/call', call, meta={}), b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":1}}']))
    put('tasks', b'\n'.join([all['call'], all['listen'], *[ask(f'tasks/{x}', {'taskId': 't2'}) for x in ['get', 'update', 'get', 'cancel']]]))
    put('headers', b'\n'.join([b'#2026-07-28 tools/call query', all['call'], b'#2026-07-28 tools/call =?base64?cXVlcnk=?=', all['call'], b'#2025-06-18', begin, b'#', all['ping']]))

def edits(put):
    book = '-- @by_month [By month]\n-- bar { x: "month", y: "total" }\nselect month, sum(price) total from sales group by month;\n\n/* md\n# Notes\n*/\n;\n\n/* input\nname: region\ntype: text\ndefault: "EU"\n*/\n;\n\nselect * from by_month;\n'
    def edit(op, cell=0, after=255, kind=0, name='', title='', settings='', text=''): return b'\1' + bytes([op, cell, after, kind]) + b''.join(b'\2' + x.encode() for x in (name, title, settings, text))
    one = {'insert': edit(0, text='select 1'), 'replace': edit(1, 1, text="select 'a;b' -- c", title='A [b]'), 'delete': edit(2, 2), 'move': edit(3, 1, 3), 'markdown': edit(0, after=0, kind=2, text='# a */ b'), 'settings': edit(1, 4, name='All of it', settings='line { x: "a" }\ndataset: by_month'),
           'input': edit(0, after=1, kind=3, text='/* input\nname: day\ntype: date\n*/')}
    for k, b in one.items(): put(k, book.encode() + b)
    put('all', b'-- About this\n\n' + book.encode() + b''.join(one.values()))
    for k, b in enumerate(x for f in ['book', 'agent'] for x in quoted_in(f'pkg/notebook/{f}_tests.blood') if '\n' in x): put(f'b{k}', b.encode() + one['insert'])

def notebook(put):
    seen = set()
    for f in sorted(os.listdir(os.path.join(ROOT, 'pkg/notebook'))):
        if f.endswith('_tests.blood'): seen |= {x for x in quoted_in(f'pkg/notebook/{f}') if 8 < len(x) < 2000}
    for k, x in enumerate(sorted(seen)):
        put(f't{k}', x.encode())
        # A chart's fields and settings alone belong to a cell too.
        if '\n' not in x and '{' in x: put(f'c{k}', f'-- {x}\nselect 1;\n'.encode())
    fields = 'x: "é", y: ["b", "c d"], color: "k", yFormat: "$,.2f", xFormat: "%b %Y", referenceLines: [{ y: 5, label: "ü" }, { x: "2024-01-01" }], sort: "-y", maxSeries: 3, stacked: false, legend: "bottom", yScale: "log", bins: 7'
    for shape in ['bar', 'line', 'area', 'scatter', 'pie', 'donut', 'radial', 'radial-line', 'radial-area', 'histogram', 'heatmap', 'calendar-heatmap', 'correlation', 'waterfall', 'range', 'bullet', 'control', 'ecdf', 'box', 'violin', 'ridgeline', 'metric', 'pivot', 'table']:
        put(shape, f'-- @n [Tïtle]\n-- {shape} {{ {fields} }}\nselect 1;\n\n/* @m\n{shape}: {{ {fields} }}\ntime: "d"\n*/\nselect * from n where a = ${{r}};\n'.encode())
    for kind in ['text', 'number', 'slider', 'dropdown', 'multiselect', 'date', 'daterange', 'checkbox', 'toggle', 'select']:
        put(f'i-{kind}', f'/* input\nname: r\ntype: {kind}\nlabel: "é"\ndefault: "2024-01-01"\nmin: 0\nmax: 10\nstep: 0.1\noptions:\n- a\n- "b: é"\n*/\n;\n\nselect ${{r}}, $r, {{{{r}}}};\n'.encode())

def tokens(put, lay):
    all = quoted_in('pkg/oauth/oauth_tests.blood')
    keys = next(x for x in all if x.startswith('{"keys": [{'))
    given = [x for x in all if x.count('.') == 2 and x.startswith('ey')]
    # The tests have some with a wrong signature, whose first two parts nobody has to accept either.
    lay([('keys', keys.encode()), ('signed', '\n'.join(x for x in given if len(x.split('.')[2]) > 60).encode())])
    for k, x in enumerate(given): put(f't{k}', x.encode())
    put('keys', (given[0] + '\n' + keys).encode())
    for k, x in enumerate(json.loads(keys)['keys']): put(f'k{k}', (given[k] + '\n' + json.dumps({'keys': [x]})).encode())

def flight(put):
    # An HTTP/2 client with a call, header compression with its table, and messages of Flight SQL.
    def frame(kind, flags, stream, body=b''): return struct.pack('>I', len(body))[1:] + bytes([kind, flags]) + struct.pack('>I', stream) + body
    def text(s): return bytes([len(s)]) + s
    def field(n, x): return bytes([n << 3 | 2, len(x)]) + x
    head = b'\x83\x86' + b'\x44' + text(b'/arrow.flight.protocol.FlightService/DoGet') + b'\x40' + text(b'authorization') + text(b'Bearer x')
    ask = field(1, b'SELECT 1')
    call = frame(4, 0, 0, struct.pack('>HI', 4, 65535)) + frame(1, 4, 1, head) + frame(0, 1, 1, b'\0' + struct.pack('>I', len(ask)) + ask)
    more = frame(1, 0, 3, b'\x83\x86') + frame(9, 4, 3, b'\xbe\xbf') + frame(8, 0, 3, struct.pack('>I', 100)) + frame(6, 0, 0, b'12345678') + frame(3, 0, 3, struct.pack('>I', 8))
    for k in (0, 1, 60, 127): put(f'call-{k}', bytes([k]) + call + more)
    kinds = {'CommandStatementQuery': field(1, b'SELECT 1') + field(2, b'tx'), 'CommandGetTables': field(2, b'a%') + field(4, b'TABLE') + b'\x28\x01', 'CommandGetSqlInfo': field(1, b'\x00\x01\x02'),
             'TicketStatementQuery': field(1, field(1, b'0123') + field(2, b'SELECT 1')), 'ActionEndTransactionRequest': field(1, b'tx') + b'\x10\x01'}
    for k, x in kinds.items():
        m = field(1, b'type.googleapis.com/arrow.flight.protocol.sql.' + k.encode()) + field(2, x)
        put(k, b'\x80' + m)
        put(k + '-descriptor', b'\x80\0' + struct.pack('>I', len(m) + 4) + b'\x08\x02' + field(2, m))

def pgwire(put):
    # Startup v3.0, v3.2, SSLRequest, CancelRequest, Simple Query, Extended Parse/Bind/Describe/Execute/Sync, SCRAM, binary numeric/array
    put('ssl-req', struct.pack('>II', 8, 80877103))
    put('cancel-v32', struct.pack('>IIi', 44, 80877102, 1234) + b'\xaa' * 32)
    body = struct.pack('>HH', 3, 2) + b'user\x00postgres\x00database\x00iceblood\x00_pq_.opt\x001\x00\x00'
    put('startup-v32', struct.pack('>I', 4 + len(body)) + body)
    put('direct-tls', b'\x16\x03\x01\x00\x05hello')
    put('simple-query', b'Q' + struct.pack('>I', 13) + b'SELECT 1\x00')
    p = b's1\x00SELECT $1::int, $2::numeric\x00' + struct.pack('>HII', 2, 23, 1700)
    b = b'p1\x00s1\x00' + struct.pack('>HHHiIH', 1, 1, 1, 4, 42, 0)
    put('extended', b'P' + struct.pack('>I', 4 + len(p)) + p + b'B' + struct.pack('>I', 4 + len(b)) + b + b'D' + struct.pack('>I', 7) + b'Sp1\x00' + b'S' + struct.pack('>I', 4))
    put('scram-init', b'SCRAM-SHA-256\x00' + struct.pack('>I', 18) + b'n,,n=u,r=abc123xyz')
    put('bin-numeric', struct.pack('>HhHHH', 1, 0, 0x4000, 2, 1234))
    put('bin-array', struct.pack('>iiiiiiiii', 1, 1, 23, 2, 1, 4, 7, -1, 0))

def arrow_read(put):
    def ipc(tbl, comp=None):
        sink = pa.BufferOutputStream()
        opts = pa.ipc.IpcWriteOptions(compression=comp) if comp else pa.ipc.IpcWriteOptions()
        with pa.ipc.new_stream(sink, tbl.schema, options=opts) as w:
            w.write_table(tbl)
        return sink.getvalue().to_pybytes()
    d = {k: v for k, v in rows(12).items() if k != 'h'}
    d['iv'] = pa.array([(1, 2, 3000), None, (-1, 0, -5000)] * 4, pa.month_day_nano_interval())
    d['lv'] = pa.array(['alpha', None, '0123456789abcdef', 'é'] * 3, pa.string_view())
    d['ls'] = pa.array(['big', None, 'utf8', ''] * 3, pa.large_string())
    d['dict'] = pa.array(['red', 'blue', None, 'red'] * 3).dictionary_encode()
    d['n'] = pa.array([None] * 12, pa.null())
    tbl = pa.table(d)
    for comp in (None, 'lz4', 'zstd'):
        put(f'scalars-{comp or "none"}', ipc(tbl, comp))
    put('nested', ipc(pa.table(nested(8))))
    put('empty', ipc(tbl.slice(0, 0)))
    put('sliced', ipc(tbl.slice(3, 5)))
    # Streams with iceblood:type metadata
    fields = [
        pa.field('j', pa.utf8(), metadata={'iceblood:type': 'JSON'}),
        pa.field('bt', pa.utf8(), metadata={'iceblood:type': 'BIT'}),
        pa.field('tz', pa.utf8(), metadata={'iceblood:type': 'TIME WITH TIME ZONE'}),
        pa.field('uh', pa.utf8(), metadata={'iceblood:type': 'UHUGEINT'}),
        pa.field('bn', pa.utf8(), metadata={'iceblood:type': 'BIGNUM'}),
        pa.field('en', pa.utf8(), metadata={'iceblood:type': "ENUM('a', 'b')"}),
    ]
    stbl = pa.table([
        pa.array(['{"k":1}', None, '[1,2]']),
        pa.array(['0101', None, '11110000']),
        pa.array(['12:34:56+02:00', None, '00:00:00-05:00']),
        pa.array(['42', None, '340282366920938463463374607431768211455']),
        pa.array(['123456789012345678901234567890', None, '-99']),
        pa.array(['a', None, 'b']),
    ], schema=pa.schema(fields))
    put('sql-types', ipc(stbl))

if __name__ == '__main__':
    target, into = sys.argv[1:3]
    os.makedirs(into, exist_ok=True)
    def put(name, b):
        with open(os.path.join(into, name), 'wb') as f: f.write(b)
    def lay(parts):
        """Writes the target's fixture beside the seeds: the files by number, and `parts` with their paths."""
        os.makedirs(into + '.fixture', exist_ok=True)
        for k, (_, b) in enumerate(parts):
            with open(f'{into}.fixture/{k}', 'wb') as f: f.write(b)
        with open(f'{into}.fixture/parts', 'w') as f: f.write('\n'.join(p for p, _ in parts))
    make = globals()[{'json': 'json_'}.get(target, target)]
    make(*[put, lay][:make.__code__.co_argcount])
    if target.startswith(('sql_', 'accents_')):
        with open(into + '.dict', 'w') as f: f.write(words())
    if target == 'catalog':
        with open(into + '.dict', 'w') as f: f.write('\n'.join(f'"{w}"' for w in ['9223372036854775807', '18446744073709551615', '-1', 'null', '[]', '{}', '\\"\\"', '1e999', 'file:///', 'http://store:9000/', 'gs://', 'abfss://', '../', '%', '\\\\ud83d', '\\xc3\\xa9', 'next-page-token',
            'gcs.oauth2.token', 'gcs.oauth2.token-expires-at', 'adls.sas-token.x', 'adls.sas-token-expires-at-ms.x', 'client.refresh-credentials-endpoint', 's3.signer.uri', 's3.remote-signing-enabled', 'write.data.path', 'expires_on', 'expires_in']))
    if target in ['ducklake_rows', 'mysql_rows']:
        with open(into + '.dict', 'w') as f: f.write('\n'.join(f'"{w}"' for w in ['9223372036854775807', '-9223372036854775808', '18446744073709551615', '-1', '\\x09', '\\x0a', '\\\\N', '\\\\x', '1e999', '../', '/w/', 's3://', 'NaN', 'int8', 'int128', 'decimal(38,38)', 'list', 'struct',
            'map', 'variant', 'geometry', 'timestamptz_ns', 'uuid', 'time_tz', 'bucket(4)', 'month', 'hour', 'identity', 'parquet', 'puffin']))
    if target == 'geo':
        with open(into + '.dict', 'w') as f: f.write('\n'.join('"' + w.replace('"', '\\"') + '"' for w in ['1e999', '-0', 'null', '[]', '{}', '"covering"', '"bbox"', '"crs"', '"xmin"', '"ymax"', '"WKB"', '"multipolygon"', '"columns"', '"i"', '"version"', '"geometry_types"']))
    if target == 'collation':
        with open(into + '.dict', 'w') as f: f.write('\n'.join(f'"{w}"' for w in ['-u-', '-ka-shifted', '-ks-level1', '-ks-identic', '-kr-', '-kn-true', '-kv-symbol', '-kf-upper', '-co-', '-x-', '-t-', 'und', '\\xcc\\x81', '\\xcc\\xa3', '\\xe3\\x82\\x99', '\\xea\\xb0\\x80', '\\xe1\\x84\\x80', '\\xe1\\x85\\xa1', '\\xef\\xbf\\xbe', '\\xf0\\x9f\\x98\\x80']))
    if target == 'adbc':
        with open(into + '.dict', 'w') as f: f.write('"\\x0a~~next~~\\x0a"\n"HTTP/1.1 200 OK\\x0d\\x0a"\n"Transfer-Encoding: chunked"\n"Iceblood-Streams: 2"\n"\\xff\\xff\\xff\\xff"\n')
    print(f'{target}: {len(os.listdir(into))} seeds')
