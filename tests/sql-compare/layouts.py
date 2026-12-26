"""layouts.py BIN SEED ROUNDS [LAYOUT]: the same rows in many valid files and tables, which have to give the same answers.

Each round makes a table of up to 6,000 rows, and sometimes 50,000, with columns of random types and patterns (runs, sorted, few values, all different, mostly NULL), and writes
it in layouts that a query must not notice:
- Parquet by pyarrow, Polars and DuckDB: every encoding, dictionaries that overflow in the middle of a chunk, pages of a few rows, both page versions,
  codecs, from the disk or by HTTP ranges, one or many files and row groups, with statistics, page indexes and bloom filters, without them, or with bounds of text that are cut short.
- Iceberg tables with these files or files of iceblood, in both format versions, with position and equality deletes, rows that were deleted, updated or merged, columns that
  were widened, renamed, dropped or added later with and without a default, partitions that changed, sort orders, and compaction. Data files of ORC and Avro, too.
Every query runs over every layout in a session of each, and in DuckDB over the first one, a file without dictionary or compression. All have to give the same.
LAYOUT runs only those whose name has it, to look into one."""
import collections, datetime, decimal, glob, http.server, json, math, os, random, shutil, struct, sys, tempfile, threading
import duckdb, fastavro, polars, pyarrow as pa, pyarrow.compute as pc, pyarrow.orc as orc, pyarrow.parquet as pq
from thrift import Thrift, written

os.environ['ICEBLOOD_BINARY'] = os.path.abspath(sys.argv[1])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../python/src'))
import iceblood

SEED, ROUNDS, ONLY = int(sys.argv[2]), int(sys.argv[3]), sys.argv[4] if len(sys.argv) > 4 else ''
D = decimal.Decimal; DAY, AT = datetime.date(2020, 1, 1), datetime.datetime(2020, 1, 1)
WORDS = ['', 'a', 'ab', 'abc', 'é', '😀 b', 'Z', 'zz top', 'https://example.com/a/very/long/path?id=', 'NULL', "it's", '10%_', '\n']
# SQL type, pyarrow type, and a value for a whole number, of which different ones may give the same.
KINDS = {
    'int': ('INT', pa.int32(), lambda n: (n * 7919) % 2 ** 32 - 2 ** 31 if n % 5 == 0 else n - 50),
    'big': ('BIGINT', pa.int64(), lambda n: [n, -n, n * 10 ** 12, 2 ** 63 - 1 - n, -2 ** 63 + n][n % 5]),
    'ids': ('BIGINT', pa.int64(), lambda n: 4 * 10 ** 17 + n * 3),
    'real': ('FLOAT', pa.float32(), lambda n: [math.nan, math.inf, -0.0, 0.0][n % 4] if n % 31 == 0 else (n % 2000 - 900) / 8),
    'dbl': ('DOUBLE', pa.float64(), lambda n: [math.nan, -math.inf, -0.0, 0.0][n % 4] if n % 37 == 0 else (n - 300) / 8),
    'dec5': ('DECIMAL(5, 2)', pa.decimal128(5, 2), lambda n: D(n % 199999 - 99999).scaleb(-2)),
    'dec15': ('DECIMAL(15, 3)', pa.decimal128(15, 3), lambda n: D((n * 7919 ** 3) % 10 ** 15 - (10 ** 15 if n % 2 else 0)).scaleb(-3)),
    'dec30': ('DECIMAL(30, 4)', pa.decimal128(30, 4), lambda n: D((n * 7919 ** 7) % 10 ** 29 * (-1 if n % 2 else 1) if n % 3 else n).scaleb(-4)),
    'txt': ('VARCHAR', pa.string(), lambda n: WORDS[n % len(WORDS)] + (str(n // len(WORDS)) if n >= len(WORDS) else '')),
    'url': ('VARCHAR', pa.string(), lambda n: 'https://example.com/' + 'p' * (n % 40) + f'/{n:06d}'),
    'bin': ('BLOB', pa.binary(), lambda n: struct.pack('>I', n * 65537 % 2 ** 32)[:n % 4 + 1]),
    'flag': ('BOOLEAN', pa.bool_(), lambda n: n % 3 == 0),
    'day': ('DATE', pa.date32(), lambda n: DAY + datetime.timedelta(days=n % 3000 - 1500)),
    'ts': ('TIMESTAMP', pa.timestamp('us'), lambda n: AT + datetime.timedelta(microseconds=(n - 100) * [1, 1000, 10 ** 6, 86400 * 10 ** 6][n % 4])),
    'tz': ('TIMESTAMPTZ', pa.timestamp('us', 'UTC'), lambda n: AT + datetime.timedelta(seconds=n * 3601)),
    'tm': ('TIME', pa.time64('us'), lambda n: (AT + datetime.timedelta(microseconds=n * 10 ** 6 + n)).time()),
    'nums': ('BIGINT[]', pa.list_(pa.int64()), lambda n: [None if (n + i) % 4 == 0 else n + i for i in range(n % 5)]),
    'reals': ('DOUBLE[]', pa.list_(pa.float64()), lambda n: [[0.0, -0.0, math.nan, 1.5][(n + i) % 4] if n % 3 else (n + i) / 4 for i in range(n % 4)]),
    'tags': ('VARCHAR[]', pa.list_(pa.string()), lambda n: [WORDS[(n + i) % 9] for i in range(n % 4)]),
    'obj': ('STRUCT(a BIGINT, b VARCHAR)', pa.struct([('a', pa.int64()), ('b', pa.string())]), lambda n: {'a': None if n % 6 == 0 else n, 'b': None if n % 7 == 0 else WORDS[n % 9]}),
    'dict': ('MAP(VARCHAR, INT)', pa.map_(pa.string(), pa.int32()), lambda n: [(f'k{i}', n + i) for i in range(n % 3)]),
}
NESTED = {'nums', 'reals', 'tags', 'obj', 'dict'}
NARROW = {'BIGINT': 'INT', 'DOUBLE': 'FLOAT', 'DECIMAL(15, 3)': 'DECIMAL(9, 3)', 'DECIMAL(30, 4)': 'DECIMAL(12, 4)'}


def column(r, kind, n):
    make = KINDS[kind][2]; few = r.choice([1, 2, 7, 60]); start = r.randrange(5000); run = r.choice([3, 40, 500]); null = r.choice([0, 0, .02, .3, .97, 1] if r.random() < .8 else [0])
    at = {'few': lambda i: start + r.randrange(few), 'runs': lambda i: start + i // run * 13, 'sorted': lambda i: start + i // 2, 'apart': lambda i: r.randrange(10 ** 6),
          'late': lambda i: start + r.randrange(few) if i < n // 2 else r.randrange(10 ** 6), 'ends': lambda i: start + (i % 9 if i % 100 else i)}[r.choice(['few', 'runs', 'sorted', 'apart', 'late', 'ends'])]
    gaps = r.random() < .5; out = []
    for i in range(n): out.append(None if (i // 300 % 3 == 1 and null if gaps else r.random() < null) else make(at(i)))
    if r.random() < .3 and kind not in NESTED:
        seen = sorted((x for x in out if x is not None and x == x), reverse=r.random() < .3); k = iter(seen + [None] * n); out = [next(k) for _ in out]
    return pa.array(out, KINDS[kind][1])


def cut_bounds(r, path):
    """Leaves only a start of the bounds of text, in footers and page indexes, as many writers do, and may drop what is optional."""
    b = open(path, 'rb').read(); n = struct.unpack('<I', b[-8:-4])[0]; m = Thrift(b[-8 - n:-8]).value(12); body = b[:-8 - n]; most = r.choice([1, 2, 8, 21]); drop = r.random() < .3
    def low(x): return x[:most] if x[:most].isascii() else x
    def high(x): return x[:most - 1] + bytes([x[most - 1] + 1]) if len(x) > most and x[:most].isascii() and x[most - 1] < 126 else x
    for g in m[4][1][1]:
        for c in g[1][1][1]:
            md = c[3][1]; text = md[3][1][1][-1].decode() in ('txt', 'url')
            if 12 in md:
                st = md[12][1]
                if text and 5 in st and 6 in st:
                    a, z = low(st[6][1]), high(st[5][1]); st[7], st[8] = (1, z == st[5][1]), (1, a == st[6][1]); st[6], st[5] = (8, a), (8, z); st.pop(1, None); st.pop(2, None)
                if drop: st.pop(r.choice([3, 4]), None)
            if 6 in c and (text or drop):
                at = c[6][1] >> 1; ix = Thrift(body[at:at + (c[7][1] >> 1)]).value(12)
                if text: ix[2], ix[3] = (9, (8, [low(x) for x in ix[2][1][1]])), (9, (8, [high(x) for x in ix[3][1][1]]))
                if drop: ix.pop(5, None); ix[4] = (5, 0)
                w = written(12, ix); c[6], c[7] = (6, len(body) << 1), (5, len(w) << 1); body += w
    f = written(12, m); open(path, 'wb').write(body + f + struct.pack('<I', len(f)) + b'PAR1')


def encodings(r, t):
    out = {}
    for f in t.schema:
        k = f.type
        if pa.types.is_nested(k): continue
        some = ['PLAIN']
        if pa.types.is_integer(k) or pa.types.is_temporal(k): some += ['DELTA_BINARY_PACKED'] * 2 + ['BYTE_STREAM_SPLIT']
        elif pa.types.is_floating(k): some += ['BYTE_STREAM_SPLIT'] * 2
        elif pa.types.is_decimal(k): some += ['BYTE_STREAM_SPLIT', 'DELTA_BYTE_ARRAY']
        elif pa.types.is_boolean(k): some += ['RLE'] * 2
        else: some += ['DELTA_LENGTH_BYTE_ARRAY', 'DELTA_BYTE_ARRAY'] * 2
        out[f.name] = r.choice(some)
    return out


def write(r, t, path, bounds=False):
    """Writes `t` in some way, and says how. With `bounds`, they are there and whole."""
    who = 'pyarrow' if bounds else r.choice(['pyarrow'] * 8 + ['polars', 'duckdb'])
    # Polars has no maps, and its times are nanoseconds, which is another type.
    if who == 'polars' and not any(pa.types.is_map(f.type) or pa.types.is_time(f.type) for f in t.schema):
        how = dict(compression=r.choice(['zstd', 'uncompressed', 'lz4', 'snappy']), statistics=r.random() < .7, row_group_size=r.choice([50, 1000, None]), data_page_size=r.choice([200, None]))
        polars.from_arrow(t).write_parquet(path, **how); return f'polars {how}'
    if who == 'duckdb':
        how = r.choice(["parquet_version v2", "row_group_size 2048", "dictionary_size_limit 5, parquet_version v2", "compression zstd"])
        db = duckdb.connect(); db.execute("set timezone = 'UTC'"); db.register('src', t); db.execute(f"copy src to '{path}' (format parquet, {how})"); return f'duckdb {how}'
    how = dict(row_group_size=r.choice([30, 299, 1000, 10 ** 6]), data_page_size=r.choice([40, 400, 5000, 2 ** 20]), write_batch_size=r.choice([1, 7, 64, 1024]), data_page_version=r.choice(['1.0', '2.0']),
               compression=r.choice(['none', 'snappy', 'zstd', 'gzip', 'lz4']), write_statistics=bounds or r.random() < .8, write_page_index=r.random() < .5, write_page_checksum=r.random() < .2, store_schema=r.random() < .5,
               use_compliant_nested_type=r.random() < .7, store_decimal_as_integer=r.random() < .4)
    if r.random() < .3: how['max_rows_per_page'] = r.choice([1, 13, 200])
    if r.random() < .6: how.update(use_dictionary=True, dictionary_pagesize_limit=r.choice([1, 60, 500, 4000, 2 ** 20]))
    else:
        some = {n: e for n, e in encodings(r, t).items() if not (how['store_decimal_as_integer'] and e == 'DELTA_BYTE_ARRAY' and pa.types.is_decimal(t.schema.field(n).type) and t.schema.field(n).type.precision <= 18)}
        how.update(use_dictionary=[f.name for f in t.schema if f.name not in some], column_encoding=some)
    # INT96 has no zone, and counts nanoseconds in 64 bits on the way.
    if how['use_dictionary'] is True and not bounds and r.random() < .3 and not any(pa.types.is_timestamp(f.type) and f.type.tz for f in t.schema) and all(x is None or x.year < 2200 for f in t.schema if pa.types.is_timestamp(f.type) for x in t[f.name].to_pylist()): how['use_deprecated_int96_timestamps'] = True
    if r.random() < .2: how['bloom_filter_options'] = {f.name: {'ndv': 1000, 'fpp': .05} for f in t.schema if not pa.types.is_nested(f.type) and not pa.types.is_boolean(f.type)}
    pq.write_table(t, path, **how)
    if r.random() < .4 and not bounds: cut_bounds(r, path); how['cut'] = True
    return f'pyarrow {how}'


def files(r, t, folder):
    os.makedirs(folder); n = t.num_rows; ends = sorted({0, n, *(r.randrange(n + 1) for _ in range(r.choice([0, 0, 1, 4])))}); parts = list(zip(ends, ends[1:])) or [(0, 0)]
    if r.random() < .1: parts.append((n, n))
    return [write(r, t.slice(a, b - a), f'{folder}/{i}.parquet') for i, (a, b) in enumerate(parts)]


class Served(http.server.BaseHTTPRequestHandler):
    """Files of this machine by HTTP, with ranges. A path is the file's."""
    protocol_version = 'HTTP/1.1'
    def log_message(s, *a): pass
    def do_GET(s):
        if not os.path.basename(s.path).endswith('.parquet') or not os.path.isfile(s.path): s.send_response(404); s.send_header('Content-Length', '0'); s.end_headers(); return
        size = os.path.getsize(s.path); a, z = 0, size - 1; asked = s.headers.get('Range', '')
        if asked.startswith('bytes='): x, y = asked[6:].split('-'); a, z = (int(x), min(int(y or size), size - 1)) if x else (max(size - int(y), 0), size - 1)
        s.send_response(206 if asked else 200); s.send_header('Content-Length', str(z - a + 1)); s.send_header('ETag', f'"{size}-{os.stat(s.path).st_mtime_ns}"'); s.send_header('Accept-Ranges', 'bytes')
        if asked: s.send_header('Content-Range', f'bytes {a}-{z}/{size}')
        s.end_headers()
        if s.command != 'HEAD':
            with open(s.path, 'rb') as f: f.seek(a); s.wfile.write(f.read(z - a + 1))
    do_HEAD = do_GET


class Quiet(http.server.ThreadingHTTPServer):
    # A session that ends drops its connections.
    def handle_error(s, *a): pass


SERVER = Quiet(('127.0.0.1', 0), Served); SERVER.daemon_threads = True; threading.Thread(target=SERVER.serve_forever, daemon=True).start()


class Layout:
    """Where the rows are: `place` stands after FROM, `how` says what was done, `db` is a session."""
    def __init__(s, r, work, name, folder=None):
        s.name, s.how, s.place, s.args = name, [], '', (folder or work, r.choice([1, 2, 4])); s.open()
    def open(s): s.db = iceblood.connect(s.args[0], init=False, workers=s.args[1], memory=1024)
    def run(s, q): s.how.append(q); return s.db.execute(q)


def table(r, t, kinds, base, work, i):
    """An Iceberg table with the rows of `t`, on some way there."""
    folder = f'{work}/lake{i}'; os.makedirs(folder); l = Layout(r, work, f'iceberg{i}', folder); l.place = 't'; names = list(kinds); v = r.choice([2, 3])
    props = {'format-version': v, **{f'write.{d}.mode': r.choice(['merge-on-read', 'copy-on-write']) for d in ('delete', 'update', 'merge')}}
    if r.random() < .5: props['write.parquet.page-row-limit'] = r.choice([5, 100])
    if r.random() < .5: props['write.parquet.dict-size-bytes'] = r.choice([50, 2000])
    if r.random() < .5: props['write.parquet.compression-codec'] = r.choice(['zstd', 'snappy', 'uncompressed', 'gzip'])
    if r.random() < .3: props['write.metadata.metrics.default'] = r.choice(['none', 'counts', 'truncate(1)', 'full'])
    plain = [n for n in names if kinds[n] not in NESTED]; late = r.choice(names) if r.random() < .4 else None; old = r.choice([n for n in names if n != late] or [None]) if r.random() < .4 else None
    # A narrower type first, for rows that fit.
    slim = next((n for n in names if KINDS[kinds[n]][0] in NARROW and n != late), None) if r.random() < .5 else None
    typ = lambda n: KINDS[kinds[n]][0]
    keys = [n for n in plain if n not in (late, slim, old) and kinds[n] not in ('real', 'dbl')]; by = ''
    if keys and r.random() < .5:
        n = r.choice(keys); ways = [f'bucket(3, {n})'] if kinds[n] != 'flag' else [n]
        if kinds[n] in ('int', 'big', 'ids', 'txt', 'url', 'dec5', 'dec15'): ways.append(f'truncate({r.choice([1, 100]) if kinds[n] not in ("txt", "url") else 1}, {n})')
        if kinds[n] in ('day', 'ts', 'tz'): ways.append(f'{r.choice(["year", "month"])}({n})')
        if len(set(map(str, t[n].to_pylist()))) < 40: ways += [n, n]
        way = r.choice(ways); by = f' PARTITIONED BY ({way})'
    # A value delete is about all partitions only if its spec has none. A field that version 1 drops stays in the spec, as void.
    extra = r.choice(['none', 'delete', 'delete', 'update', 'merge', 'equal']); moves = by and (extra == 'equal' or r.random() < .4); void = moves and r.random() < .5
    first = [n for n in names if n != late]; now = lambda n: 'was' if n == old else n
    l.run(f"CREATE TABLE t (k BIGINT, gone INT, {', '.join(f'{now(n)} {NARROW[typ(n)] if n == slim else typ(n)}' for n in first)}){by} WITH ({', '.join(f"'{k}' = '{x}'" for k, x in props.items())})")
    src = f"'{base}'"; n = t.num_rows
    def put(where): l.run(f"INSERT INTO t (k, gone, {', '.join(now(c) for c in first)}) SELECT k, 1, {', '.join(first)} FROM {src} WHERE {where}")
    done = "false"
    if slim:
        most = '2000000000' if typ(slim) == 'BIGINT' else '99999'; done = f"(k % 3 = 0 AND ({slim} IS NULL OR " + (f'{slim}::FLOAT::DOUBLE = {slim}' if typ(slim) == 'DOUBLE' else f'{slim} BETWEEN -{most} AND {most}') + '))'
        put(done); l.run(f'ALTER TABLE t ALTER COLUMN {now(slim)} TYPE {typ(slim)}')
    # Rows that are somewhere else first, or twice, or not to stay.
    if extra in ('delete', 'equal'): l.run(f"INSERT INTO t (k, gone, {', '.join(now(c) for c in first)}) SELECT -k - 1, 2, {', '.join(first)} FROM {src} WHERE k % 4 < 2")
    at = r.randrange(n + (extra != 'equal')); put(f'NOT {done} AND k < {at}')
    if moves:
        l.run(f'ALTER TABLE t DROP PARTITION FIELD {way}')
        if void: l.how.append('the field stays as void'); metadata(folder, kept_as_void)
        if extra != 'equal': l.run(f'ALTER TABLE t ADD PARTITION FIELD bucket({r.choice([1, 3])}, k)')
    put(f'NOT {done} AND k >= {at}')
    if extra == 'equal':
        # The one more row gives the newest spec a manifest.
        l.run(f"INSERT INTO t (k, gone, {', '.join(now(c) for c in first)}) SELECT -{n} - 1, 2, {', '.join(first)} FROM {src} WHERE k = 0")
        more = t.filter(pc.less(pc.bit_wise_and(t['k'], 3), 2)); more = pa.concat_tables([more, t.slice(0, 1)]); more = more.set_column(0, 'k', pa.array([-1 - x for x in more['k'].to_pylist()[:-1]] + [-n - 1], pa.int64()))
        by = ['k'] + r.sample(keys, r.choice([0, min(len(keys), 1), min(len(keys), 2)])); l.how.append(f'an equality delete by {by}'); delete_equal(r, folder, more.select(by))
    if extra == 'delete': l.run(f'DELETE FROM t WHERE k < 0 AND k % {r.choice([2, 3])} = 0'); l.run('DELETE FROM t WHERE k < 0')
    if old: l.run(f'ALTER TABLE t RENAME COLUMN was TO {old}')
    if r.random() < .5: l.run('ALTER TABLE t DROP COLUMN gone'); gone = False
    else: gone = True
    if late:
        # With a default, the files from before have it for every row.
        x = next((x for x in t[late].to_pylist() if x is not None), None); given = quoted(kinds[late], x) if v == 3 and late in plain and x is not None and x == x and r.random() < .6 else None
        l.run(f'ALTER TABLE t ADD COLUMN {late} {typ(late)}' + (f' DEFAULT {given}' if given else ''))
        l.run(f'UPDATE t SET {late} = s.{late} FROM {src} s WHERE t.k = s.k AND s.{late} IS DISTINCT FROM t.{late}')
    c = r.choice(names)
    if extra == 'update': l.run(f'UPDATE t SET {c} = NULL WHERE k % 5 = 0'); l.run(f'UPDATE t SET {c} = s.{c} FROM {src} s WHERE t.k = s.k AND t.k % 5 = 0')
    if extra == 'merge':
        l.run('UPDATE t SET k = -1 - k WHERE k % 7 = 3')
        l.run(f"MERGE INTO t USING {src} s ON t.k = s.k WHEN NOT MATCHED BY SOURCE THEN DELETE WHEN NOT MATCHED THEN INSERT (k, {', '.join(names)}) VALUES (s.k, {', '.join('s.' + x for x in names)})")
    if plain and r.random() < .3:
        l.run(f"ALTER TABLE t WRITE ORDERED BY {', '.join(f'{x} {r.choice(["ASC", "DESC"])} NULLS {r.choice(["FIRST", "LAST"])}' for x in r.sample(plain, min(len(plain), 2)))}")
        l.run("CALL system.rewrite_data_files(table => 't', strategy => 'sort', options => map('rewrite-all', 'true'))")
    elif r.random() < .3: l.run(f"CALL system.rewrite_data_files(table => 't', options => map('rewrite-all', '{r.choice(['true', 'false'])}'))")
    return l


def metadata(folder, change):
    """Changes the newest metadata of a table, in a new file."""
    meta = f'{folder}/t/metadata'; n = max(int(os.path.basename(p)[1:].split('.')[0]) for p in glob.glob(f'{meta}/v*.metadata.json')); m = json.load(open(f'{meta}/v{n}.metadata.json')); change(m)
    json.dump(m, open(f'{meta}/v{n + 1}.metadata.json', 'w')); open(f'{meta}/version-hint.text', 'w').write(str(n + 1))


def kept_as_void(m):
    """What version 1 leaves of a partition field that is dropped."""
    now = next(s for s in m['partition-specs'] if s['spec-id'] == m['default-spec-id']); was = next(s for s in m['partition-specs'] if s['fields']); now['fields'] = [{**f, 'transform': 'void'} for f in was['fields']]


def read_avro(p):
    with open(p.removeprefix('file://'), 'rb') as f: q = fastavro.reader(f); rows = list(q); return rows, q.writer_schema, {k: v for k, v in q.metadata.items() if not k.startswith('avro.')}


def put_avro(p, rows, schema, keys):
    with open(p, 'wb') as f: fastavro.writer(f, schema, rows, metadata=keys)
    return os.path.getsize(p)


def fields_of(m): return next(s for s in m['schemas'] if s['schema-id'] == m['current-schema-id'])['fields']


def avro_type(k, typ, ids, at):
    """The Avro type of Arrow's `k`, which has the Iceberg type `typ`, and a function for lists of values. Field IDs only with `ids`."""
    of = lambda n: {'field-id': n} if ids else {}
    if pa.types.is_struct(k):
        inner = [avro_type(k.field(f['name']).type, f['type'], ids, f['id']) for f in typ['fields']]
        return {'type': 'record', 'name': f'r{at}', 'fields': [{'name': f['name'], 'type': ['null', x], 'default': None, **of(f['id'])} for f, x in zip(typ['fields'], inner)]}
    if pa.types.is_map(k): return {'type': 'map', 'values': ['null', avro_type(k.item_type, typ['value'], ids, 0)], **({'key-id': typ['key-id'], 'value-id': typ['value-id']} if ids else {})}
    if pa.types.is_list(k): return {'type': 'array', 'items': ['null', avro_type(k.value_type, typ['element'], ids, 0)], **({'element-id': typ['element-id']} if ids else {})}
    if pa.types.is_decimal(k): return {'type': 'fixed', 'name': f'd{at}', 'size': next(b for b in range(1, 17) if 10 ** k.precision < 2 ** (8 * b - 1)), 'logicalType': 'decimal', 'precision': k.precision, 'scale': k.scale}
    if pa.types.is_timestamp(k): return {'type': 'long', 'logicalType': 'timestamp-micros', 'adjust-to-utc': k.tz is not None}
    if pa.types.is_date(k): return {'type': 'int', 'logicalType': 'date'}
    if pa.types.is_time(k): return {'type': 'long', 'logicalType': 'time-micros'}
    return {pa.int32(): 'int', pa.int64(): 'long', pa.float32(): 'float', pa.float64(): 'double', pa.string(): 'string', pa.binary(): 'bytes', pa.bool_(): 'boolean'}[k]


def write_avro(r, t, path, fields, ids):
    """Moments go as whole numbers, so that no zone is asked for."""
    typ = {f['name']: f for f in fields}; schema = {'type': 'record', 'name': 'table', 'fields': [{'name': f.name, 'type': ['null', avro_type(f.type, typ[f.name]['type'], ids, typ[f.name]['id'])], 'default': None, **({'field-id': typ[f.name]['id']} if ids else {})} for f in t.schema]}
    def values(c, k):
        if pa.types.is_timestamp(k) or pa.types.is_time(k): c = c.cast(pa.int64())
        elif pa.types.is_date(k): c = c.cast(pa.int32())
        c = c.to_pylist(); return [None if x is None else dict(x) for x in c] if pa.types.is_map(k) else c
    cols = [values(t[f.name], f.type) for f in t.schema]; how = dict(codec=r.choice(['null', 'deflate']), sync_interval=r.choice([1, 500, 16000]))
    with open(path, 'wb') as f: fastavro.writer(f, fastavro.parse_schema(schema), [dict(zip(t.column_names, x)) for x in zip(*cols)], **how)
    return f'avro {how}'


def write_orc(r, t, path):
    how = dict(compression=r.choice(['uncompressed', 'zlib', 'snappy', 'zstd', 'lz4']), stripe_size=r.choice([1000, 100_000, 64 << 20]), batch_size=r.choice([10, 100, 1024]), row_index_stride=r.choice([1000, 10_000]), dictionary_key_size_threshold=r.choice([0, .5, 1]), file_version=r.choice(['0.11', '0.12']))
    orc.write_table(t, path, **how); return f'orc {how}'


def turned(r, folder, kinds):
    """Writes some of the data files that a table has again as ORC or Avro. Their names are found by the table's mapping, or Avro's by field IDs."""
    out = []; m = json.load(open(max(glob.glob(f'{folder}/t/metadata/v*.metadata.json'), key=lambda p: int(os.path.basename(p)[1:].split('.')[0])))); fields = fields_of(m)
    now = next(x for x in m['snapshots'] if x['snapshot-id'] == m['current-snapshot-id']); lists, schema, keys = read_avro(now['manifest-list'])
    for x in lists:
        rows, inner, about = read_avro(x['manifest_path'])
        for i, e in enumerate(rows):
            d = e['data_file']
            # pyarrow 27 can't read back every page of deltas that it wrote.
            try: t = pq.read_table(d['file_path'].removeprefix('file://')).select([f['name'] for f in fields])
            except OSError: continue
            as_orc = r.random() < .5 and not any(pa.types.is_time(f.type) for f in t.schema)
            # The types that pyarrow reads depend on the writer: nanoseconds of INT96, long binaries of Polars, no zone without the stored schema.
            t = t.cast(pa.schema([(c, KINDS[kinds[c]][1] if c in kinds else pa.int64()) for c in t.column_names]))
            if r.random() < .15: continue
            path = f'{folder}/t/data/{os.path.basename(x["manifest_path"])[:8]}-{i}.{"orc" if as_orc else "avro"}'; os.makedirs(os.path.dirname(path), exist_ok=True)
            out.append(write_orc(r, t, path) if as_orc else write_avro(r, t, path, fields, r.random() < .6))
            for key in ('column_sizes', 'split_offsets', *(('lower_bounds', 'upper_bounds', 'value_counts', 'null_value_counts', 'nan_value_counts') if r.random() < .4 else ())):
                if key in d: d[key] = None
            d.update(file_path=path, file_format='ORC' if as_orc else 'AVRO', file_size_in_bytes=os.path.getsize(path))
        x['manifest_length'] = put_avro(x['manifest_path'], rows, inner, about)
    put_avro(now['manifest-list'], lists, schema, keys); return out


def delete_equal(r, folder, gone):
    """Adds an equality delete file with the rows `gone` to the table, which iceblood reads but doesn't write."""
    def change(m):
        meta = f'{folder}/t/metadata'; now = next(x for x in m['snapshots'] if x['snapshot-id'] == m['current-snapshot-id']); seq = m['last-sequence-number'] + 1; snap = now['snapshot-id'] + 1; fields = [f for f in fields_of(m) if f['name'] in gone.column_names]
        lists, schema, keys = read_avro(now['manifest-list']); given = max((x for x in lists if x['content'] == 0), key=lambda x: x['partition_spec_id']); rows, inner, about = read_avro(given['manifest_path'])
        kind = r.choice(['PARQUET', 'PARQUET', 'AVRO']); path = f'{folder}/t/data/equal.{kind.lower()}'; os.makedirs(os.path.dirname(path), exist_ok=True); ids = {f['name']: f['id'] for f in fields}
        if kind == 'AVRO': write_avro(r, gone, path, fields, True)
        else: pq.write_table(gone.cast(pa.schema([pa.field(f.name, f.type, True, {'PARQUET:field_id': str(ids[f.name])}) for f in gone.schema])), path, row_group_size=r.choice([10, 10 ** 6]), use_dictionary=r.random() < .5, data_page_size=r.choice([50, 10 ** 6]))
        e = rows[0]; e.update(status=1, snapshot_id=snap, sequence_number=None, file_sequence_number=None); d = e['data_file']
        for key in d:
            if key not in ('partition', 'spec_id'): d[key] = None
        d.update(content=2, file_path=path, file_format=kind, record_count=gone.num_rows, file_size_in_bytes=os.path.getsize(path), equality_ids=list(ids.values()))
        size = put_avro(f'{meta}/equal-m0.avro', [e], inner, {**about, 'content': 'deletes'})
        lists.append({**{key: None for key in given}, 'manifest_path': f'{meta}/equal-m0.avro', 'manifest_length': size, 'partition_spec_id': given['partition_spec_id'], 'content': 1, 'sequence_number': seq, 'min_sequence_number': seq, 'added_snapshot_id': snap,
                      **{key: 0 for key in given if key.endswith(('_count', '_rows'))}, **{key: 1 for key in given if key.startswith('added_') and key.endswith('files_count')}, 'added_rows_count': gone.num_rows})
        put_avro(f'{meta}/snap-equal.avro', lists, schema, {**keys, 'snapshot-id': str(snap), 'sequence-number': str(seq)})
        m['snapshots'].append({**now, 'snapshot-id': snap, 'parent-snapshot-id': now['snapshot-id'], 'sequence-number': seq, 'manifest-list': f'{meta}/snap-equal.avro', 'summary': {'operation': 'delete'}})
        m.update({'last-sequence-number': seq, 'current-snapshot-id': snap}); m.get('refs', {}).get('main', {}).update({'snapshot-id': snap}); m.setdefault('snapshot-log', []).append({'snapshot-id': snap, 'timestamp-ms': m['last-updated-ms']})
    metadata(folder, change)


def added(r, t, kinds, work, i):
    """An Iceberg table of files that others wrote, some rows of which are deleted by value, or deleted and inserted again."""
    folder = f'{work}/lake{i}'; os.makedirs(folder); l = Layout(r, work, f'added{i}', folder); l.place = 't'; v = r.choice([2, 3])
    # Rows that an equality delete takes out again.
    equal = r.random() < .5; more = t.slice(0, r.randint(1, t.num_rows)); more = more.set_column(0, 'k', pa.array([-1 - x for x in more['k'].to_pylist()], pa.int64()))
    rows = pa.concat_tables([t, more]) if equal else t; keys = [n for n, k in kinds.items() if k not in NESTED and k not in ('real', 'dbl')]
    # A file belongs to one partition, so each value of the column gets its own.
    few = [n for n in keys if len(pc.unique(t[n])) <= 20]; by = r.choice(few) if few and not equal and r.random() < .5 else None
    if by:
        os.makedirs(f'{work}/given{i}')
        for j, x in enumerate(pc.unique(t[by]).to_pylist()): l.how.append(write(r, t.filter(pc.is_null(t[by]) if x is None else pc.fill_null(pc.equal(t[by], pa.scalar(x, t[by].type)), False)), f'{work}/given{i}/{j}.parquet', bounds=True))
    else: l.how += files(r, rows, f'{work}/given{i}')
    l.run(f"CREATE TABLE t (k BIGINT, {', '.join(f'{n} {KINDS[k][0]}' for n, k in kinds.items())}){f' PARTITIONED BY ({by})' if by else ''} WITH ('format-version' = '{v}', 'write.delete.mode' = 'merge-on-read')")
    l.run(f"CALL system.add_files(table => 't', source_table => '`parquet`.`{work}/given{i}`')")
    if r.random() < .7: l.how += turned(r, folder, kinds)
    if equal: also = ['k'] + r.sample(keys, r.choice([0, min(len(keys), 2)])); l.how.append(f'an equality delete by {also}'); delete_equal(r, folder, more.select(also))
    if r.random() < .6:
        m = r.choice([2, 9, 100]); l.run(f"CREATE TEMP TABLE kept AS SELECT * FROM t WHERE k % {m} = 1"); l.run(f'DELETE FROM t WHERE k % {m} = 1'); l.run('INSERT INTO t SELECT * FROM kept')
    return l


def quoted(kind, x):
    if isinstance(x, bytes): return "'" + ''.join(f'\\x{b:02X}' for b in x) + "'::BLOB"
    if isinstance(x, str): return "'" + x.replace("'", "''") + "'"
    return str(x) if isinstance(x, (bool, int)) else f"'{x}'::{KINDS[kind][0]}"


class Ask:
    """Makes queries over the columns `kinds`, with literals from the rows."""
    def __init__(s, r, t, kinds): s.r, s.t, s.kinds, s.names = r, t, kinds, list(kinds); s.plain = [n for n in s.names if kinds[n] not in NESTED]; s.raw = {n: t[n].to_pylist() for n in ['k', *s.names]}
    def value(s, n):
        kind = s.kinds.get(n, 'big'); x = next((x for x in (s.r.choice(s.raw[n]) for _ in range(9)) if x is not None), None) if s.r.random() < .8 else None
        return quoted(kind, KINDS[kind][2](s.r.randrange(9000)) if x is None else x)
    def one(s):
        r = s.r; n = r.choice(s.names + ['k']); kind = s.kinds.get(n, 'big')
        if r.random() < .15: return f'{n} IS {r.choice(["", "NOT "])}NULL'
        if kind == 'nums': return r.choice([f'len({n}) > {r.randrange(5)}', f'list_contains({n}, {r.choice([x for l in s.raw[n] for x in l or [] if x is not None][:50] or [1])})', f'{n}[1] > {r.randrange(6000)}'])
        if kind == 'reals': return r.choice([f'list_contains({n}, 0)', f"list_contains({n}, 'nan'::DOUBLE)", f'{n}[1] = 0', f'{n} = [1.5::DOUBLE, 0]', f'{n}[2] >= 0.5'])
        if kind == 'tags': return r.choice([f"list_contains({n}, 'ab')", f"{n}[2] = 'abc'", f'len({n}) = 2'])
        if kind == 'obj': return r.choice([f'{n}.a > {r.randrange(6000)}', f"{n}.b = 'ab'", f'{n}.a IS NULL', f"{n}.b LIKE 'a%'", f'{n}.b IS NOT NULL'])
        if kind == 'dict': return r.choice([f"{n}['k0'] > {r.randrange(6000)}", f'cardinality({n}) = 1'])
        if kind == 'flag': return r.choice([n, f'NOT {n}', f'{n} = {r.choice(["true", "false"])}', f'{n} IS DISTINCT FROM true'])
        v = lambda: s.value(n)
        some = [f'{n} {r.choice(["=", "=", "<>", "<", "<=", ">", ">="])} {v()}'] * 3 + [f'{n} BETWEEN {v()} AND {v()}', f'{n} {r.choice(["", "NOT "])}IN ({", ".join(v() for _ in range(r.choice([1, 2, 5, 20])))})', f'{n} IS NOT DISTINCT FROM {v()}', f'coalesce({n}, {v()}) >= {v()}']
        if kind in ('txt', 'url'): some += [f"{n} LIKE '{r.choice(['a', 'https://example.com/ppp', 'z', 'é'])}%'", f"{n} LIKE '%{r.choice(['1', 'pp/00', 'top', '😀', 'NULL'])}%'", f'length({n}) > {r.choice([0, 2, 30])}', f"{n} ILIKE 'Z%'", f"{n} = ''"]
        if kind in ('day', 'ts', 'tz'): some += [f'year({n}) = {r.choice([2016, 2019, 2020, 2021])}', f"date_trunc('month', {n}) < {v()}"]
        if kind in ('int', 'big', 'ids'): some += [f'{n} % 7 = {r.randrange(7)}', f'{n}::VARCHAR LIKE \'%{r.randrange(10)}\'']
        same = [m for m in s.plain if m != n and s.kinds.get(m) == kind]
        if same: some += [f'{n} {r.choice(["=", "<"])} {r.choice(same)}'] * 2
        return r.choice(some)
    def where(s):
        r = s.r; k = r.choice([0, 1, 1, 1, 2, 2, 3])
        if k == 0: return ''
        out = s.one()
        for _ in range(k - 1): out = f'({out}) {r.choice(["AND", "AND", "OR"])} ({s.one()})'
        return f' WHERE {"NOT " if r.random() < .1 else ""}({out})'
    def part(s, n):
        """Something that needs only a part of a column, or its length."""
        kind = s.kinds.get(n, 'big')
        some = {'nums': [f'{n}[1]', f'{n}[2]', f'len({n})'], 'reals': [f'{n}[2]', f'len({n})'], 'tags': [f'{n}[1]', f'len({n}[2])'], 'obj': [f'{n}.a', f'{n}.b', f'length({n}.b)'], 'dict': [f"{n}['k0']", f'cardinality({n})'],
                'txt': [f'length({n})', f'strlen({n})', f'{n}[:2]'], 'url': [f'length({n})', f'strlen({n})'], 'day': [f'year({n})'], 'ts': [f"date_trunc('hour', {n})"]}.get(kind, [n])
        return s.r.choice(some)
    def total(s, n): x = s.part(n) if s.r.random() < .7 else n; return s.r.choice([f'max({x})', f'min({x})', f'count({x})', f'count(DISTINCT {x})'] + ([f'sum({x})'] * 3 if x.startswith(('len', 'strlen', 'card')) or s.kinds.get(n) == 'nums' and x.endswith(']') else []))
    def several(s):
        r = s.r; w = r.choice(['', '', s.where()]); own = r.random() < .3; rich = [n for n in s.names if s.kinds[n] in NESTED or s.kinds[n] in ('txt', 'url')] or s.names; n = r.choice(rich)
        return f"SELECT {', '.join(f'(SELECT {s.total(x)} FROM $T{s.where() if own else w})' for x in r.sample([n, n, r.choice(rich), r.choice(s.names)], r.choice([2, 3])))}"
    def query(s):
        r = s.r; w = s.where(); some = lambda k: r.sample(s.names, min(len(s.names), r.randint(1, k))); p = r.choice(s.plain or ['k']); q = r.choice(s.plain or ['k']); n = r.choice(s.names); num = [x for x in s.plain if s.kinds[x] in ('int', 'real', 'dbl', 'dec5', 'dec15')] or ['k']
        return r.choice([
            lambda: f"SELECT {', '.join(['k'] + some(4))} FROM $T{w}", lambda: f"SELECT {', '.join(some(3))} FROM $T{w}", lambda: f'SELECT * EXCLUDE (k), k FROM $B{w}',
            lambda: f'SELECT count(*), count({n}), min({p}), max({p}), count(DISTINCT {q}), sum({r.choice(num)}) FROM $T{w}', lambda: f'SELECT count(*) FROM $T{w}', lambda: f'SELECT min({p}), max({q}), min(k), max(k) FROM $T',
            lambda: f'SELECT {p}, count(*), min({q}), max(k), sum({r.choice(num)}) FROM $T{w} GROUP BY {p}{r.choice(["", " HAVING count(*) > 1"])}', lambda: f'SELECT {p}, {q} AS q, count({n}) FROM $T{w} GROUP BY ALL',
            lambda: f'SELECT {p}, k FROM $T{w} ORDER BY {p} {r.choice(["ASC", "DESC"])} NULLS {r.choice(["FIRST", "LAST"])}, k LIMIT {r.choice([1, 10, 700])} OFFSET {r.choice([0, 0, 5])}', lambda: f'SELECT k, {n} FROM $T{w} ORDER BY k {r.choice(["ASC", "DESC"])} LIMIT {r.choice([3, 50])}',
            lambda: f'SELECT DISTINCT {p}, {q} IS NULL FROM $T{w}', lambda: f'SELECT DISTINCT {n} FROM $T{w}', lambda: f'SELECT arg_max(k, k), arg_min({p}, k) FROM $T{w}',
            lambda: f'SELECT count(*), sum(a.k), max(b.k) FROM $T a JOIN (SELECT * FROM $T ORDER BY k LIMIT 40) b ON a.{p} = b.{p}', lambda: f'SELECT k, {n} FROM $T WHERE {p} IN (SELECT {p} FROM $T{w} ORDER BY k LIMIT 3)',
            lambda: f'SELECT k, row_number() OVER (PARTITION BY {p} ORDER BY k), lag({q}) OVER (ORDER BY k) FROM $T{w}', lambda: f'SELECT count(*) FILTER (WHERE {s.one()}), count(*) FILTER (WHERE {s.one()}) FROM $T{w}',
            # Several scans of one table, which may be shared.
            *[s.several] * 3,
            lambda: f"SELECT {', '.join(s.total(r.choice(s.names)) for _ in range(4))} FROM $T{w}", lambda: f"SELECT k, {', '.join(s.part(r.choice(s.names)) for _ in range(3))} FROM $T{w}", lambda: f'SELECT {s.part(n)} AS v, {s.total(r.choice(s.names))}, count(*) FROM $T{w} GROUP BY 1',
            lambda: f'SELECT {p}, {q} AS q, count(*), grouping({p}) FROM $T{w} GROUP BY {r.choice(["ROLLUP", "CUBE"])} ({p}, {q})', lambda: f"SELECT {p}, string_agg(k::VARCHAR, ',' ORDER BY k), list({n} ORDER BY k) FROM $T{w} GROUP BY {p}",
            lambda: f'SELECT count(*), sum(a.k) FROM $T a WHERE {r.choice(["", "NOT "])}EXISTS (SELECT 1 FROM $T b WHERE b.{p} = a.{p} AND b.k {r.choice(["<", ">", "<>"])} a.k{" AND b.k % 5 = 0" if r.random() < .5 else ""})',
            lambda: f'SELECT k, {q} FROM $T WHERE {p} {r.choice(["", "NOT "])}IN (SELECT {p} FROM $T{w} ORDER BY k LIMIT 9) AND k % 3 = 0', lambda: f'SELECT a.k, b.k AS o FROM (SELECT * FROM $T{w}) a {r.choice(["LEFT", "FULL"])} JOIN (SELECT * FROM $T WHERE k % 50 < 2) b ON a.k = b.k + 1 AND a.{p} IS NOT DISTINCT FROM b.{p}',
            lambda: f'SELECT quantile_disc({p}, 0.3), count(DISTINCT ({p}, {q})) FROM $T{w}', lambda: f'SELECT {p}, max(k) FROM $T{w} GROUP BY {p} ORDER BY max(k) DESC LIMIT 5',
            lambda: f'SELECT k, sum(k) OVER (PARTITION BY {p} ORDER BY k ROWS BETWEEN 3 PRECEDING AND CURRENT ROW), first_value({n}) OVER (PARTITION BY {q} ORDER BY k) FROM $T{w}',
        ])()
    def in_order(s):
        """Makes a query about the order of the rows, which only files keep."""
        r = s.r; w = s.where(); n = r.choice(s.names)
        return r.choice([f'SELECT k, {n} FROM $T{w} LIMIT {r.choice([1, 10, 500])} OFFSET {r.choice([0, 0, 7, 1500])}', f'SELECT k, row_number() OVER () FROM $T{w}', f'SELECT {n} FROM $T LIMIT {r.choice([3, 2000])}', f'SELECT min(k), max(k), count(*) FROM (SELECT k FROM $T{w} LIMIT 900)'])


def plain(x):
    """A value without what differs in form only: DuckDB keeps the sign of zero, and its maps are dictionaries in Python, not pairs."""
    if isinstance(x, float): return x + 0.0
    if isinstance(x, (tuple, list)): return type(x)(plain(y) for y in x)
    if isinstance(x, dict): return {k: plain(y) for k, y in x.items()} if 'a' in x else list(x.items())
    return x


def rows_of(db, q):
    try: return sorted(repr(plain(x)) for x in db.execute(q).fetchall())
    except (iceblood.Error, duckdb.Error) as e: return f'error: {str(e).splitlines()[0][:300]}'


def round_of(seed):
    r = random.Random(seed); n = r.choice([1, 9, 300, 300, 2000, 2000, 6000, 6000] * 2 + [50_000]); kinds = {}
    for kind in r.sample(list(KINDS), r.randint(3, 9)):
        for j in range(r.choice([1, 1, 2])): kinds[kind if j == 0 else f'{kind}_{j}'] = kind
    # Names lead `cut_bounds` to the text, so those keep theirs.
    t = pa.table({'k': pa.array(range(n), pa.int64()), **{c: column(r, kind, n) for c, kind in kinds.items()}})
    work = tempfile.mkdtemp(prefix='layouts-'); base = f'{work}/base.parquet'; pq.write_table(t, base, compression='none', use_dictionary=False, row_group_size=10 ** 6)
    first = Layout(r, work, 'plain'); first.place = f"'{base}'"; all = [first]; bad = 0; cols = ', '.join(kinds)
    for i in range(9):
        own = random.Random(f'{seed} {i}'); what = own.choice(['parquet', 'parquet', 'parquet', 'iceberg', 'iceberg', 'added', 'added'])
        if ONLY and ONLY != f'{what}{i}': continue
        try:
            if what == 'iceberg': l = table(own, t, kinds, base, work, i)
            elif what == 'added': l = added(own, t, kinds, work, i)
            else:
                l = Layout(own, work, f'parquet{i}'); l.how += files(own, t, f'{work}/p{i}'); l.place = f"'{work}/p{i}/*.parquet'"
                if own.random() < .4: l.how.append('by HTTP'); l.place = 'read_parquet([' + ', '.join(f"'http://127.0.0.1:{SERVER.server_port}{work}/p{i}/{k}.parquet'" for k in range(len(l.how) - 1)) + '])'
        except iceblood.Error as e: bad += 1; print(f'WRONG seed {seed} {what}{i}: it could not be made: {str(e)[:600]}', flush=True); continue
        all.append(l)
    # In a file, DuckDB 2.0.1 rules out lists with NaN by the greatest number that the statistics have.
    duck = duckdb.connect(); duck.execute(f"set timezone = 'UTC'; create table base as from '{base}'"); a = Ask(r, t, kinds); wrong = {}
    for j in range(QUERIES if n < 50_000 else QUERIES // 4):
        ordered = j % 10 == 9; q = (a.in_order() if ordered else a.query()) if j else f'SELECT k, {cols} FROM $T'; ask = lambda db, place: rows_of(db, q.replace('$T', place).replace('$B', f'(SELECT k, {cols} FROM {place})')); want = ask(duck, 'base')
        for l in all:
            if ordered and not l.name.startswith(('plain', 'parquet')): continue
            got = ask(l.db, l.place)
            if 'ended with code' in got: l.open()
            if l is first:
                counts['queries'] += 1; counts['refused'] += isinstance(want, str) or isinstance(got, str); known = got
                # What one engine refuses is another test's matter, but all layouts have to agree. A crash is never fine.
                if isinstance(want, str) != isinstance(got, str) and 'ended with code' not in got: unlike[str(got if isinstance(got, str) else 'only DuckDB refuses')[:90]] += 1; want = got
                if isinstance(want, str): want = got
            counts['compared'] += 1
            # What is wrong with the plain file, too, is told once.
            if got == want or got == known and l is not first: continue
            if (l.name, ordered) in wrong: continue
            wrong[l.name, ordered] = True; bad += 1
            less = lambda x, y: x if isinstance(x, str) else f'{len(x)} rows, such as ' + str([z for z in x if isinstance(y, str) or z not in set(y)][:3])[:600]
            print(f'WRONG seed {seed} {l.name}: {q}\n  expected: {less(want, got)}\n  {l.name}: {less(got, want)}\n  made by ' + '\n    '.join(x[:700] for x in l.how), flush=True)
    for l in all: l.db.close()
    shutil.rmtree(work); return bad


QUERIES = 60; counts = {'queries': 0, 'refused': 0, 'compared': 0}; unlike = collections.Counter(); bad = 0
for seed in range(SEED, SEED + ROUNDS):
    bad += round_of(seed)
    if (seed - SEED) % 10 == 9: print(f'to {seed}: {counts}', flush=True)
if unlike: print('refused by one engine only:', dict(unlike))
print(f'{ROUNDS} rounds, {counts["queries"]} queries ({counts["refused"]} refused), {counts["compared"]} comparisons, {bad} wrong'); sys.exit(bad > 0)
