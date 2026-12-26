"""layouts.py BIN SEED ROUNDS [LAYOUT]: the same rows in many valid files and tables, which have to give the same answers.

Each round makes a table of up to 6,000 rows, and sometimes 50,000, with columns of random types and patterns (runs, sorted, few values, all different, mostly NULL), and writes
it in layouts that a query must not notice:
- Parquet by pyarrow, Polars and DuckDB: every encoding, dictionaries that overflow in the middle of a chunk, pages of a few rows, both page versions,
  codecs, from the disk or by HTTP ranges, one or many files and row groups, with statistics, page indexes and bloom filters, without them, or with bounds of text that are cut short.
- Iceberg tables with these files or files of iceblood, in both format versions, with position and equality deletes, rows that were deleted, updated or merged, columns that
  were widened, renamed, dropped or added later with and without a default, partitions that changed, sort orders, text indexes, and compaction, also while another
  writer inserts and deletes. Two writers at once, files that are listed twice, files of a partition with NaN in them. Data files of ORC and Avro, too.
The types include the ends of dates and timestamps, days around the date line, nanoseconds, UBIGINT, TINYINT, VARIANT (whole or shredded) and GEOMETRY.
Every query runs over every layout in a session of each, and in DuckDB over the first one, a file without dictionary or compression. All have to give the same.
LAYOUT runs only those whose name has it, to look into one."""
import collections, datetime, decimal, glob, http.server, json, math, os, random, re, shutil, struct, sys, tempfile, threading
import duckdb, fastavro, polars, pyarrow as pa, pyarrow.compute as pc, pyarrow.orc as orc, pyarrow.parquet as pq
from thrift import Thrift, written

os.environ['ICEBLOOD_BINARY'] = os.path.abspath(sys.argv[1])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../python/src'))
import iceblood

SEED, ROUNDS, ONLY = int(sys.argv[2]), int(sys.argv[3]), sys.argv[4] if len(sys.argv) > 4 else ''
D = decimal.Decimal; DAY, AT = datetime.date(2020, 1, 1), datetime.datetime(2020, 1, 1)
LAST = 2 ** 63 - 1
WORDS = ['', 'a', 'ab', 'abc', 'é', '😀 b', 'Z', 'zz top', 'https://example.com/a/very/long/path?id=', 'NULL', "it's", '10%_', '\n', 'é%x', 'e\u0301 Ab-c']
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
    # Whole numbers in Python, as its moments don't reach these: the ends of the types, where an infinite one is next to the last there is.
    'ns': ('TIMESTAMP_NS', pa.timestamp('ns'), lambda n: [LAST, LAST - 1, -LAST, 1 - LAST][n % 4] if n % 23 == 0 else 1577836800 * 10 ** 9 + (n % 80_000 - 100) * [1, 1000, 10 ** 9 + 1, 86400 * 10 ** 9][n % 4]),
    'far': ('TIMESTAMP', pa.timestamp('us'), lambda n: [LAST, LAST - 1, -LAST, 0][n % 4] if n % 5 == 0 else (n % 90_000 - 3000) * 10 ** 14 + n),
    'eon': ('DATE', pa.date32(), lambda n: [2 ** 31 - 1, 2 ** 31 - 2, 1 - 2 ** 31, 0][n % 4] if n % 5 == 0 else (n - 3000) * 200),
    'zone': ('TIMESTAMPTZ', pa.timestamp('us', 'UTC'), lambda n: datetime.datetime(2011, 12, 27) + datetime.timedelta(minutes=n % 600 * 17)),
    'ubig': ('UBIGINT', pa.uint64(), lambda n: 2 ** 64 - 1 - n if n % 3 == 0 else n), 'tiny': ('TINYINT', pa.int8(), lambda n: n % 256 - 128),
    # What a variant is made from is a whole number, too: `variants` turns it into one.
    'var': ('VARIANT', pa.struct([pa.field('metadata', pa.binary(), False), pa.field('value', pa.binary(), False)]), lambda n: n), 'geo': ('GEOMETRY', pa.binary(), lambda n: shape(n)),
    'dict': ('MAP(VARCHAR, INT)', pa.map_(pa.string(), pa.int32()), lambda n: [(f'k{i}', n + i) for i in range(n % 3)]),
}
NESTED = {'nums', 'reals', 'tags', 'obj', 'dict', 'var', 'geo'}
# Compared as text: Python lacks these values, or tells them in another way. Format version 3 is the first with NEWER.
WHOLE, NEWER = {'ns', 'far', 'eon'}, {'ns', 'var', 'geo'}; ODD = WHOLE | NEWER | {'zone'}; OWN = ODD | {'ubig', 'tiny'}  # what `write_avro` and equality deletes leave out
NARROW = {'BIGINT': 'INT', 'DOUBLE': 'FLOAT', 'DECIMAL(15, 3)': 'DECIMAL(9, 3)', 'DECIMAL(30, 4)': 'DECIMAL(12, 4)'}


def shape(n):
    """A geometry in WKB: points, none of them, a line, or a triangle."""
    x, y = n % 1000 / 4 - 120, n % 77 / 2; at = lambda *ps: b''.join(struct.pack('<2d', *q) for q in ps)
    return [struct.pack('<BI', 1, 1) + at((x, y)), struct.pack('<BI', 1, 1) + at((math.nan, math.nan)) if n % 5 == 0 else struct.pack('<BI', 1, 1) + at((-x, y)),
            struct.pack('<BII', 1, 2, 2) + at((x, y), (x + 1, y)), struct.pack('<BIII', 1, 3, 1, 4) + at((x, y), (x + 2, y), (x, y + 2), (x, y))][n % 4]


def variants(r, c, work):
    """Variants of one form or of several for the whole numbers `c`, as their bytes. Numbers of different types are never equal, so that no form of a group is chosen by chance."""
    forms = ['s::VARIANT', "('t' || s)::VARIANT", "{'a': s, 'b': 'x' || s % 9}::VARIANT", '[s, s + 1]::VARIANT', "(DATE '2020-01-01' + (s % 999)::INT)::VARIANT", '(s + 0.5)::DOUBLE::VARIANT', "{'a': s, 'c': {'d': 'y'}}::VARIANT", '(s % 99999 + 1.25)::DECIMAL(9, 2)::VARIANT', "make_timestamp_ns(s)::VARIANT", "{'a': 'none' || s}::VARIANT"]
    some = r.sample(forms, r.choice([1, 1, 2, 5])); run = r.choice([1, 40, 900]); path = f'{work}/variants.parquet'; db = duckdb.connect(); db.register('src', pa.table({'i': pa.array(range(len(c)), pa.int64()), 's': c}))
    db.execute(f"copy (select case when s is not null then case i // {run} % {len(some)} {' '.join(f'when {i} then {x}' for i, x in enumerate(some))} end end as v from src order by i) to '{path}' (format parquet, shredding {{v: 'NULL'}})")
    return pq.read_table(path)['v'].combine_chunks().cast(KINDS['var'][1])


def listed(t, n):
    """The values of a column in Python. Those of WHOLE are whole numbers."""
    c = t[n]; return (c.cast(pa.int32()) if pa.types.is_date32(c.type) else c.cast(pa.int64())).to_pylist() if n.split('_')[0] in WHOLE else c.to_pylist()


def named(path):
    """Gives columns the types that pyarrow has no name for, by their own names: VARIANT and GEOMETRY."""
    b = open(path, 'rb').read(); n = struct.unpack('<I', b[-8:-4])[0]; m = Thrift(b[-8 - n:-8]).value(12); at = 1; es = m[2][1][1]
    def past(i):
        i += 1
        for _ in range(es[i - 1].get(5, (5, 0))[1] >> 1): i = past(i)
        return i
    while at < len(es):
        kind = es[at][4][1].decode().split('_')[0]
        if kind in ('var', 'geo'): es[at].pop(6, None); es[at][10] = (12, {16: (12, {1: (3, 1)})} if kind == 'var' else {17: (12, {})})
        at = past(at)
    f = written(12, m); open(path, 'wb').write(b[:-8 - n] + f + struct.pack('<I', len(f)) + b'PAR1')


def rich(t): return any(n.split('_')[0] in ('var', 'geo') for n in t.column_names)


def by_duckdb(r, t, path, how):
    """DuckDB's file with the rows of `t`, whose variants may be split into columns."""
    db = duckdb.connect(); db.execute("set timezone = 'UTC'"); src = 'src'
    if rich(t): pq.write_table(t, path + '.tmp.parquet'); named(path + '.tmp.parquet'); src = f"'{path}.tmp.parquet'"
    else: db.register('src', t)
    if (vs := [n for n in t.column_names if n.startswith('var')]) and (way := r.choice([None, 'NULL', 'BIGINT', 'VARCHAR', 'STRUCT(a BIGINT, b VARCHAR)', 'BIGINT[]'])): how += f", shredding {{{', '.join(f'{v}: \'{way}\'' for v in vs)}}}"
    try: db.execute(f"copy (from {src}) to '{path}' (format parquet, {how})")
    # DuckDB 2.0.1 fails for some variants of several types that it splits by itself.
    except duckdb.ConversionException: how = how.split(', shredding')[0] + f", shredding {{{', '.join(f'{v}: \'NULL\'' for v in vs)}}}"; db.execute(f"copy (from {src}) to '{path}' (format parquet, {how})")
    if rich(t): os.remove(path + '.tmp.parquet')
    # It doesn't say that a column without a value is a geometry.
    if any(n.startswith('geo') and t[n].null_count == len(t) for n in t.column_names): named(path)
    return f'duckdb {how}'


def column(r, kind, n):
    make = KINDS[kind][2]; few = r.choice([1, 2, 7, 60]); start = r.randrange(5000); run = r.choice([3, 40, 500]); null = r.choice([0, 0, .02, .3, .97, 1] if r.random() < .8 else [0])
    at = {'few': lambda i: start + r.randrange(few), 'runs': lambda i: start + i // run * 13, 'sorted': lambda i: start + i // 2, 'apart': lambda i: r.randrange(10 ** 6),
          'late': lambda i: start + r.randrange(few) if i < n // 2 else r.randrange(10 ** 6), 'ends': lambda i: start + (i % 9 if i % 100 else i)}[r.choice(['few', 'runs', 'sorted', 'apart', 'late', 'ends'])]
    gaps = r.random() < .5; out = []
    for i in range(n): out.append(None if (i // 300 % 3 == 1 and null if gaps else r.random() < null) else make(at(i)))
    if r.random() < .3 and kind not in NESTED:
        seen = sorted((x for x in out if x is not None and x == x), reverse=r.random() < .3); k = iter(seen + [None] * n); out = [next(k) for _ in out]
    return pa.array(out, pa.int64() if kind == 'var' else KINDS[kind][1])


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
    if who == 'polars' and not rich(t) and not any(pa.types.is_map(f.type) or pa.types.is_time(f.type) for f in t.schema):
        how = dict(compression=r.choice(['zstd', 'uncompressed', 'lz4', 'snappy']), statistics=r.random() < .7, row_group_size=r.choice([50, 1000, None]), data_page_size=r.choice([200, None]))
        polars.from_arrow(t).write_parquet(path, **how); return f'polars {how}'
    if who == 'duckdb':
        how = r.choice(["parquet_version v2", "row_group_size 2048", "dictionary_size_limit 5, parquet_version v2", "compression zstd"])
        return by_duckdb(r, t, path, how)
    split = ''
    # pyarrow's encodings and pages for what DuckDB has split.
    if rich(t) and r.random() < .5: split = by_duckdb(r, t, path, 'row_group_size 122880') + ', then '; t = pq.read_table(path, partitioning=None)
    how = dict(row_group_size=r.choice([30, 299, 1000, 10 ** 6]), data_page_size=r.choice([40, 400, 5000, 2 ** 20]), write_batch_size=r.choice([1, 7, 64, 1024]), data_page_version=r.choice(['1.0', '2.0']),
               compression=r.choice(['none', 'snappy', 'zstd', 'gzip', 'lz4']), write_statistics=bounds or r.random() < .8, write_page_index=r.random() < .5, write_page_checksum=r.random() < .2, store_schema=r.random() < .5,
               use_compliant_nested_type=r.random() < .7, store_decimal_as_integer=r.random() < .4)
    if r.random() < .3: how['max_rows_per_page'] = r.choice([1, 13, 200])
    if r.random() < .6: how.update(use_dictionary=True, dictionary_pagesize_limit=r.choice([1, 60, 500, 4000, 2 ** 20]))
    else:
        some = {n: e for n, e in encodings(r, t).items() if not (how['store_decimal_as_integer'] and e == 'DELTA_BYTE_ARRAY' and pa.types.is_decimal(t.schema.field(n).type) and t.schema.field(n).type.precision <= 18)}
        how.update(use_dictionary=[f.name for f in t.schema if f.name not in some], column_encoding=some)
    # INT96 has no zone, and counts nanoseconds in 64 bits on the way.
    if how['use_dictionary'] is True and not bounds and r.random() < .3 and not any(pa.types.is_timestamp(f.type) and (f.type.tz or f.name.split('_')[0] in ODD) for f in t.schema) and all(x is None or x.year < 2200 for f in t.schema if pa.types.is_timestamp(f.type) for x in t[f.name].to_pylist()): how['use_deprecated_int96_timestamps'] = True
    if r.random() < .2: how['bloom_filter_options'] = {f.name: {'ndv': 1000, 'fpp': .05} for f in t.schema if not pa.types.is_nested(f.type) and not pa.types.is_boolean(f.type)}
    pq.write_table(t, path, **how)
    if rich(t): named(path)
    if r.random() < .4 and not bounds: cut_bounds(r, path); how['cut'] = True
    return f'{split}pyarrow {how}'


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


class Wrong(Exception): pass


class Layout:
    """Where the rows are: `place` stands after FROM, `how` says what was done, `db` is a session."""
    def __init__(s, r, work, name, folder=None):
        s.name, s.how, s.place, s.args = name, [], '', (folder or work, r.choice([1, 2, 4])); s.open()
    def open(s): s.db = iceblood.connect(s.args[0], init=False, workers=s.args[1], memory=1024)
    def run(s, q): s.how.append(q); return s.db.execute(q)
    def check(s, q, want):
        """Fails if `q`, asked on the way, doesn't give the one row `want`."""
        got = s.run(q).fetchall()
        if got != [want]: raise Wrong(f'{q} gives {got[:3]}, not {want}, after\n    ' + '\n    '.join(x[:400] for x in s.how))
    def again(s): return iceblood.connect(s.args[0], init=False, workers=1, memory=512)


def table(r, t, kinds, base, work, i):
    """An Iceberg table with the rows of `t`, on some way there."""
    folder = f'{work}/lake{i}'; os.makedirs(folder); l = Layout(r, work, f'iceberg{i}', folder); l.place = 't'; names = list(kinds); v = 3 if NEWER & set(kinds.values()) else r.choice([2, 3]); texts = [n for n in names if kinds[n] in ('txt', 'url')]
    props = {'format-version': v, **{f'write.{d}.mode': r.choice(['merge-on-read', 'copy-on-write']) for d in ('delete', 'update', 'merge')}}
    if r.random() < .5: props['write.parquet.page-row-limit'] = r.choice([5, 100])
    if r.random() < .5: props['write.parquet.dict-size-bytes'] = r.choice([50, 2000])
    if r.random() < .5: props['write.parquet.compression-codec'] = r.choice(['zstd', 'snappy', 'uncompressed', 'gzip'])
    if r.random() < .3: props['write.metadata.metrics.default'] = r.choice(['none', 'counts', 'truncate(1)', 'full'])
    plain = [n for n in names if kinds[n] not in NESTED]; late = r.choice(names) if r.random() < .4 else None; old = r.choice([n for n in names if n != late] or [None]) if r.random() < .4 else None
    # A narrower type first, for rows that fit.
    slim = next((n for n in names if KINDS[kinds[n]][0] in NARROW and n != late), None) if r.random() < .5 else None
    typ = lambda n: KINDS[kinds[n]][0]; search = r.choice(texts) if texts and r.random() < .5 else None; search = None if search == late else search
    if search and r.random() < .6: props['write.parquet.row-group-size-bytes'] = r.choice([2048, 20000])
    keys = [n for n in plain if n not in (late, slim, old) and kinds[n] not in ('real', 'dbl')]; by = ''
    if keys and r.random() < .5:
        n = r.choice(keys); ways = [f'bucket(3, {n})'] if kinds[n] != 'flag' else [n]
        if kinds[n] in ('int', 'big', 'ids', 'txt', 'url', 'dec5', 'dec15'): ways.append(f'truncate({r.choice([1, 100]) if kinds[n] not in ("txt", "url") else 1}, {n})')
        if kinds[n] in ('day', 'ts', 'tz'): ways.append(f'{r.choice(["year", "month"])}({n})')
        if len(pc.unique(t[n])) < 40: ways += [n, n]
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
    # An index from before the last rows. The compaction below moves its rows, and may do so into more partitions than there were.
    if search: l.run(f'CREATE INDEX ON t USING text ({now(search)})')
    if r.random() < .3: rivals(r, l, put, f'NOT {done} AND k >= {at}', at, n, now(r.choice(first)))
    else: put(f'NOT {done} AND k >= {at}')
    if extra == 'equal':
        # The one more row gives the newest spec a manifest.
        l.run(f"INSERT INTO t (k, gone, {', '.join(now(c) for c in first)}) SELECT -{n} - 1, 2, {', '.join(first)} FROM {src} WHERE k = 0")
        more = t.filter(pc.less(pc.bit_wise_and(t['k'], 3), 2)); more = pa.concat_tables([more, t.slice(0, 1)]); more = more.set_column(0, 'k', pa.array([-1 - x for x in more['k'].to_pylist()[:-1]] + [-n - 1], pa.int64()))
        some = [x for x in keys if kinds[x] not in OWN]; by = ['k'] + r.sample(some, r.choice([0, min(len(some), 1), min(len(some), 2)])); l.how.append(f'an equality delete by {by}'); delete_equal(r, folder, more.select(by))
    if extra == 'delete': l.run(f'DELETE FROM t WHERE k < 0 AND k % {r.choice([2, 3])} = 0'); l.run('DELETE FROM t WHERE k < 0')
    if old: l.run(f'ALTER TABLE t RENAME COLUMN was TO {old}')
    if r.random() < .5: l.run('ALTER TABLE t DROP COLUMN gone'); gone = False
    else: gone = True
    if late:
        # With a default, the files from before have it for every row.
        x = next((x for x in listed(t, late) if x is not None), None); given = quoted(kinds[late], x) if v == 3 and late in plain and x is not None and x == x and r.random() < .6 else None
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
    elif search or r.random() < .3:
        if search and keys and not moves and not by and r.random() < .7: l.run(f'ALTER TABLE t ADD PARTITION FIELD {r.choice([f"bucket(3, {r.choice(keys)})", "bucket(2, k)"])}')
        small = r.choice([3000, 30_000]); options = f"'rewrite-all', '{r.choice(['true', 'true', 'false'])}'" + (f", 'target-file-size-bytes', '{small}', 'min-file-size-bytes', '1', 'max-file-size-bytes', '{small * 2}'" if n < 50_000 and r.random() < .6 else '')
        call = f"CALL system.rewrite_data_files(table => 't', options => map({options}))"
        if r.random() < .4: beside(r, l, call, first if not late else names, src)
        else: l.run(call)
    if v == 3: l.check('SELECT count(*) - count(DISTINCT _row_id) FROM t', (0,))
    return l


def rivals(r, l, put, where, at, n, c):
    """Puts the rest of the rows by two writers. One changes its own rows before it commits, and has to begin again if the other one took their ids."""
    mid = r.randint(at, n); other = l.again(); mine = l.db
    def one():
        own = f'k BETWEEN {at} AND {mid - 1} AND k % 3 = 0'; l.run('BEGIN'); put(f'{where} AND k < {mid}'); l.run(f'CREATE OR REPLACE TEMP TABLE own AS SELECT * FROM t WHERE {own}')
        l.run(f'UPDATE t SET {c} = NULL WHERE {own}'); l.run(f'UPDATE t SET {c} = own.{c} FROM own WHERE t.k = own.k AND t.k BETWEEN {at} AND {mid - 1}')
    one(); l.how.append('-- by another writer:'); l.db = other; put(f'{where} AND k >= {mid}'); l.how.append('-- by the first one:'); l.db = mine; other.close()
    try: l.run('COMMIT')
    except iceblood.Error as e:
        if 'another writer' not in str(e): raise
        l.how.append(f'-- {str(e)[:80]}'); one(); l.run('COMMIT')


def beside(r, l, call, names, src):
    """Runs `call` while another writer inserts rows, deletes them, and deletes and inserts others."""
    m = r.choice([3, 7]); cols = ', '.join(['k'] + names); said = []
    def work():
        other = l.again()
        try:
            for q in (f'INSERT INTO t ({cols}) SELECT -1 - k, {", ".join(names)} FROM {src} WHERE k % {m} = 0', f'DELETE FROM t WHERE k % {m} = 1', f'INSERT INTO t ({cols}) SELECT {cols} FROM {src} WHERE k % {m} = 1', 'DELETE FROM t WHERE k < 0'):
                for left in range(20)[::-1]:
                    try: other.execute(q); break
                    except iceblood.Error as e:
                        if not left or not any(x in str(e) for x in ('another writer', 'conflict')): raise
        except iceblood.Error as e: said.append(e)
        other.close()
    l.how.append(f'beside the next: rows inserted and deleted, by {m}'); it = threading.Thread(target=work); it.start()
    try: l.run(call)
    except iceblood.Error as e:
        if 'another writer' not in str(e) and 'conflict' not in str(e): raise
    finally: it.join()
    if said: raise said[0]


def twice(r, l, t, kinds, keys, work, i):
    """Lists a file of other rows twice, in one partition or in two. Statements reach both or say that they can't, and at last the rows go."""
    m = r.choice([1, 40, 700]); more = pa.concat_tables([t] * (m // max(t.num_rows, 1) + 1)).slice(0, m) if t.num_rows else t
    n = r.choice(keys) if keys and r.random() < .5 else None
    if n: x = more[n][0]; more = more.set_column(more.schema.get_field_index(n), n, pa.chunked_array([pa.array([x] * len(more), more[n].type)]))
    m = len(more); more = more.set_column(0, 'k', pa.array([-1 - j for j in range(m)], pa.int64())); os.makedirs(f'{work}/twice{i}'); l.how.append(write(r, more, f'{work}/twice{i}/0.parquet', bounds=True))
    add = f"CALL system.add_files(table => 't', source_table => '`parquet`.`{work}/twice{i}`', check_duplicate_files => false)"; l.run(add)
    if n: l.run(f'ALTER TABLE t ADD PARTITION FIELD {n}')
    l.run(add); left = [-1 - j for j in range(m)]; l.check('SELECT count(*), sum(k) FROM t WHERE k < 0', (2 * m, 2 * sum(left)))
    for part, d in [(p, r.choice([2, 3, 5])) for p in r.sample([0, 1], r.choice([1, 2]))]:
        try: l.run(f'DELETE FROM t WHERE k < 0 AND abs(k) % {d} = {part}')
        except iceblood.Error as e:
            if 'lists in two partitions' not in str(e) and 'one entry of a data file' not in str(e): raise
            l.how.append(f'-- {str(e)[:90]}'); break
        left = [k for k in left if -k % d != part]; l.check('SELECT count(*), coalesce(sum(k), 0) FROM t WHERE k < 0', (2 * len(left), 2 * sum(left)))
    l.run('DELETE FROM t WHERE k < 0'); l.check('SELECT count(*) FROM t WHERE k < 0', (0,))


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
    folder = f'{work}/lake{i}'; os.makedirs(folder); l = Layout(r, work, f'added{i}', folder); l.place = 't'; v = 3 if NEWER & set(kinds.values()) else r.choice([2, 3])
    # Rows that an equality delete takes out again.
    equal = r.random() < .5; more = t.slice(0, r.randint(1, t.num_rows)); more = more.set_column(0, 'k', pa.array([-1 - x for x in more['k'].to_pylist()], pa.int64()))
    rows = pa.concat_tables([t, more]) if equal else t; keys = [n for n, k in kinds.items() if k not in NESTED and k not in ('real', 'dbl')]
    # A file belongs to one partition, so each value of the column gets its own.
    few = [n for n in keys if kinds[n] != 'ubig' and len(pc.unique(t[n])) <= 20]; by = r.choice(few) if few and not equal and r.random() < .5 else None
    # NaN hides from the bounds of a file, which alone say its partition. A table takes only files that count them.
    real = [n for n, k in kinds.items() if k in ('real', 'dbl') and len(pc.unique(t[n])) <= 20 and pc.any(pc.is_nan(t[n])).as_py()]; hides = r.choice(real) if real and not equal and r.random() < .7 else None
    if hides:
        by = None; os.makedirs(f'{work}/given{i}'); seen = {x for x in listed(t, hides) if x is not None and x == x}; host = r.choice(sorted(seen) or [None]); c = pc.fill_null(pc.equal(t[hides], t[hides]), False)
        for j, x in enumerate([None, *sorted(seen)]):
            some = pc.is_null(t[hides]) if x is None else pc.fill_null(pc.equal(t[hides], x), False)
            if x == host: some = pc.or_(some, pc.and_(pc.is_valid(t[hides]), pc.invert(c)))
            os.makedirs(f'{work}/given{i}/{j}'); l.how.append(write(r, t.filter(some), f'{work}/given{i}/{j}/0.parquet', bounds=True))
    elif by:
        os.makedirs(f'{work}/given{i}')
        for j, x in enumerate(pc.unique(t[by])): l.how.append(write(r, t.filter(pc.fill_null(pc.equal(t[by], x), False) if x.is_valid else pc.is_null(t[by])), f'{work}/given{i}/{j}.parquet', bounds=True))
    else: l.how += files(r, rows, f'{work}/given{i}')
    l.run(f"CREATE TABLE t (k BIGINT, {', '.join(f'{n} {KINDS[k][0]}' for n, k in kinds.items())}){f' PARTITIONED BY ({by or hides})' if by or hides else ''} WITH ('format-version' = '{v}', 'write.delete.mode' = 'merge-on-read')")
    if hides:
        for j in range(len(seen) + 1):
            try: l.run(f"CALL system.add_files(table => 't', source_table => '`parquet`.`{work}/given{i}/{j}`')")
            except iceblood.Error as e: l.how.append(f'-- {str(e)[:90]}'); l.run(f"INSERT INTO t SELECT * FROM '{work}/given{i}/{j}/0.parquet'")
    else: l.run(f"CALL system.add_files(table => 't', source_table => '`parquet`.`{work}/given{i}`')")
    if not OWN & set(kinds.values()) and not hides and r.random() < .7: l.how += turned(r, folder, kinds); l.db.close(); l.open()  # a session keeps the manifests that it has read
    if equal: some = [x for x in keys if kinds[x] not in OWN]; also = ['k'] + r.sample(some, r.choice([0, min(len(some), 2)])); l.how.append(f'an equality delete by {also}'); delete_equal(r, folder, more.select(also))
    if not by and not hides and r.random() < .3: twice(r, l, t, kinds, [x for x in keys if kinds[x] != 'ubig'], work, i)
    if r.random() < .6:
        m = r.choice([2, 9, 100]); l.run(f"CREATE TEMP TABLE kept AS SELECT * FROM t WHERE k % {m} = 1"); l.run(f'DELETE FROM t WHERE k % {m} = 1'); l.run('INSERT INTO t SELECT * FROM kept')
    return l


def quoted(kind, x):
    if kind in WHOLE:
        most = 2 ** 31 - 1 if kind == 'eon' else LAST; typ = KINDS[kind][0]
        return f"'{'-' if x < 0 else ''}infinity'::{typ}" if abs(x) == most else f"make_{typ.lower()}({x})"
    if isinstance(x, bytes): return "'" + ''.join(f'\\x{b:02X}' for b in x) + "'::BLOB"
    if isinstance(x, str): return "'" + x.replace("'", "''") + "'"
    return str(x) if isinstance(x, (bool, int)) else f"'{x}'::{KINDS[kind][0]}"


class Ask:
    """Makes queries over the columns `kinds`, with literals from the rows."""
    def __init__(s, r, t, kinds): s.r, s.t, s.kinds, s.names = r, t, kinds, list(kinds); s.plain = [n for n in s.names if kinds[n] not in NESTED]; s.raw = {n: listed(t, n) for n in ['k', *s.names] if kinds.get(n) not in ('var', 'geo')}
    def value(s, n):
        kind = s.kinds.get(n, 'big'); x = next((x for x in (s.r.choice(s.raw[n]) for _ in range(9)) if x is not None), None) if s.r.random() < .8 else None
        return quoted(kind, KINDS[kind][2](s.r.randrange(9000)) if x is None else x)
    def one(s):
        r = s.r; n = r.choice(s.names + ['k']); kind = s.kinds.get(n, 'big')
        if r.random() < .06: return f'NOT coalesce({s.one()}, {r.choice(["NULL", "NULL", "false", "true"])})'
        if r.random() < .15: return f'{n} IS {r.choice(["", "NOT "])}NULL'
        if kind == 'nums': return r.choice([f'len({n}) > {r.randrange(5)}', f'list_contains({n}, {r.choice([x for l in s.raw[n] for x in l or [] if x is not None][:50] or [1])})', f'{n}[1] > {r.randrange(6000)}'])
        if kind == 'reals': return r.choice([f'list_contains({n}, 0)', f"list_contains({n}, 'nan'::DOUBLE)", f'{n}[1] = 0', f'{n} = [1.5::DOUBLE, 0]', f'{n}[2] >= 0.5'])
        if kind == 'tags': return r.choice([f"list_contains({n}, 'ab')", f"{n}[2] = 'abc'", f'len({n}) = 2'])
        if kind == 'obj': return r.choice([f'{n}.a > {r.randrange(6000)}', f"{n}.b = 'ab'", f'{n}.a IS NULL', f"{n}.b LIKE 'a%'", f'{n}.b IS NOT NULL'])
        if kind == 'var': return r.choice([f"variant_extract({n}, 'a')::BIGINT > {r.randrange(6000)}" if r.random() < .01 else f"TRY_CAST(variant_extract({n}, 'a') AS BIGINT) > {r.randrange(6000)}", f"variant_extract({n}, 'b')::VARCHAR = 'x{r.randrange(9)}'", f"variant_typeof({n}) = '{r.choice(['INT64', 'VARCHAR', 'DATE', 'DOUBLE'])}'", f'TRY_CAST({n} AS BIGINT) < {r.randrange(6000)}', f"{n}::VARCHAR LIKE 't%'"])
        if kind == 'geo': x, y = r.randrange(-130, 130), r.randrange(-1, 40); return r.choice([f"{n} && 'POLYGON(({x} {y}, {x + 9} {y}, {x + 9} {y + 5}, {x} {y}))'::GEOMETRY"] * 3 + [f"ST_AsText({n}) LIKE 'POINT%'"])
        if kind == 'dict': return r.choice([f"{n}['k0'] > {r.randrange(6000)}", f'cardinality({n}) = 1'])
        if kind == 'flag': return r.choice([n, f'NOT {n}', f'{n} = {r.choice(["true", "false"])}', f'{n} IS DISTINCT FROM true'])
        v = lambda: s.value(n)
        some = [f'{n} {r.choice(["=", "=", "<>", "<", "<=", ">", ">="])} {v()}'] * 3 + [f'{n} BETWEEN {v()} AND {v()}', f'{n} {r.choice(["", "NOT "])}IN ({", ".join(v() for _ in range(r.choice([1, 2, 5, 20])))})', f'{n} IS NOT DISTINCT FROM {v()}', f'coalesce({n}, {v()}) >= {v()}']
        if kind in ('txt', 'url'): some += [f"{n} LIKE '{r.choice(['a', 'https://example.com/ppp', 'z', 'é'])}%'", f"{n} LIKE '%{r.choice(['1', 'pp/00', 'top', '😀', 'NULL'])}%'", f'length({n}) > {r.choice([0, 2, 30])}', f"{n} ILIKE 'Z%'", f"{n} = ''", f"{n} ILIKE 'éA%{r.choice(['', 'X', '%'])}' ESCAPE 'A'", f"contains({n} COLLATE NFC, 'é')", f"({n} COLLATE NFC) LIKE 'é%'"] + [f"hasToken({n}, '{r.choice(s.tokens(n))}')"] * 4
        if kind in ('ts', 'ns', 'far', 'eon', 'zone', 'day'): some += [f"strftime({n}, '%Y-%m-%d') > '{r.choice(['2020-01-05', '2262-04-11', 'a'])}'"]
        if kind in ('zone', 'tz', 'ts', 'day'): some += [f"{n} - INTERVAL '{r.choice(['1 day', '2 days', '1 month'])}' < {v()}"]
        if kind in ('day', 'ts', 'tz'): some += [f'year({n}) = {r.choice([2016, 2019, 2020, 2021])}', f"date_trunc('month', {n}) < {v()}"]
        if kind in ('int', 'big', 'ids'): some += [f'{n} % 7 = {r.randrange(7)}', f'{n}::VARCHAR LIKE \'%{r.randrange(10)}\'']
        same = [m for m in s.plain if m != n and s.kinds.get(m) == kind]
        if same: some += [f'{n} {r.choice(["=", "<"])} {r.choice(same)}'] * 2
        return r.choice(some)
    def tokens(s, n):
        """Words that a search may find in `n`."""
        x = next((x for x in (s.r.choice(s.raw[n]) for _ in range(9)) if x), '') if s.raw[n] else ''; return re.findall(r'[a-zA-Zé0-9]+', x) + ['ab', 'https']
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
                'txt': [f'length({n})', f'strlen({n})', f'{n}[:2]'], 'url': [f'length({n})', f'strlen({n})'], 'day': [f'year({n})'], 'ts': [f"date_trunc('hour', {n})", f"strftime({n}, '%Y-%m-%d')"], 'var': [f"variant_extract({n}, 'a')", f"variant_extract({n}, 'b')::VARCHAR", f"split_part(variant_typeof({n}), '(', 1)", f'TRY_CAST({n} AS BIGINT)'], 'geo': [f'ST_AsText({n})', f'octet_length(ST_AsWKB({n}))'],
                **{x: [f"strftime({n}, '%Y-%m-%d')", f'year({n})', n] for x in ('ns', 'far', 'eon')}, 'zone': [f"{n} - INTERVAL '1 day'", f"{n} + INTERVAL '1 day'", f"date_trunc('day', {n})"]}.get(kind, [n])
        return s.r.choice(some)
    def total(s, n):
        x = s.part(n) if s.r.random() < .7 else n
        # Which of two variants is the greater isn't the matter here.
        if s.kinds.get(n) == 'var' and x in (n, f"variant_extract({n}, 'a')"): return f'count({s.r.choice(["", "DISTINCT "])}{x})'
        return s.r.choice([f'max({x})', f'min({x})', f'count({x})', f'count(DISTINCT {x})'] + ([f'sum({x})'] * 3 if x.startswith(('len', 'strlen', 'card')) or s.kinds.get(n) == 'nums' and x.endswith(']') else []))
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
            lambda: f'SELECT b.k, {r.choice(["", "NOT "])}EXISTS (SELECT 1 FROM (SELECT k, {r.choice(["NULL::INT", "NULL::BOOLEAN", n])} AS f FROM $T ORDER BY k LIMIT 10) a WHERE a.f IS NULL {r.choice(["OR b.k IS NULL", "OR b.k = a.k", "AND b.k > a.k"])}) FROM $T b{w}',
            lambda: f'SELECT k, count(*) OVER (ORDER BY {(x := r.choice(num))} RANGE BETWEEN {r.choice(["0.0099999999999999995", "1", "0.01", "0.75" if s.kinds.get(x, "").startswith("dec") else "0.5::DOUBLE"])} PRECEDING AND CURRENT ROW) FROM $T{w}',
            lambda: f"SELECT k, (MAP {{to_days((k % 40)::INT): k}})[INTERVAL '1 month'] FROM $T{w}",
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
    # The package gives whole numbers of over 63 bits inside of lists as decimals.
    if isinstance(x, D) and x.as_tuple().exponent == 0: return int(x)
    if isinstance(x, (tuple, list)): return type(x)(plain(y) for y in x)
    if isinstance(x, dict): return {k: plain(y) for k, y in x.items()} if 'a' in x else list(x.items())
    return x


def as_text(db, q):
    """`q` with the columns as text whose values Python lacks. `db` is DuckDB, with the rows in `base`."""
    try: types = [x[1] for x in db.execute('DESCRIBE ' + q.replace('$T', 'base').replace('$B', 'base')).fetchall()]
    except duckdb.Error: return q
    if not any(re.search('TIMESTAMP|DATE|VARIANT|GEOMETRY', x) for x in types): return q
    return f"SELECT {', '.join(f'c{i}::VARCHAR' if re.search('TIMESTAMP|DATE|VARIANT|GEOMETRY', x) else f'c{i}' for i, x in enumerate(types))} FROM ({q}) x({', '.join(f'c{i}' for i in range(len(types)))})"


def rows_of(db, q):
    try: return sorted(repr(plain(x)) for x in db.execute(q).fetchall())
    except (iceblood.Error, duckdb.Error) as e: return f'error: {str(e).splitlines()[0][:300]}'


def round_of(seed):
    r = random.Random(seed); n = r.choice([1, 9, 300, 300, 2000, 2000, 6000, 6000] * 2 + [50_000]); kinds = {}
    for kind in r.sample(list(KINDS), r.randint(3, 9)):
        for j in range(r.choice([1, 1, 2])): kinds[kind if j == 0 else f'{kind}_{j}'] = kind
    # Names lead `cut_bounds` to the text, so those keep theirs.
    work = tempfile.mkdtemp(prefix='layouts-'); base = f'{work}/base.parquet'; made = {c: column(r, kind, n) for c, kind in kinds.items()}
    t = pa.table({'k': pa.array(range(n), pa.int64()), **{c: variants(r, x, work) if kinds[c] == 'var' else x for c, x in made.items()}})
    pq.write_table(t, base, compression='none', use_dictionary=False, row_group_size=10 ** 6); odd = ODD & set(kinds.values())
    if rich(t): named(base)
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
        except (iceblood.Error, Wrong) as e: bad += 1; print(f'WRONG seed {seed} {what}{i}: it could not be made: {str(e)[:3000]}', flush=True); continue
        all.append(l)
    # In a file, DuckDB 2.0.1 rules out lists with NaN by the greatest number that the statistics have.
    duck = duckdb.connect(); duck.execute(f"set timezone = 'UTC'; create table base as from '{base}'"); duck.execute(TOKEN); a = Ask(r, t, kinds); wrong = {}
    if 'zone' in kinds.values(): zone = r.choice(['Pacific/Apia', 'America/New_York', 'UTC']); [db.execute(f"set timezone = '{zone}'") for db in (duck, *(l.db for l in all))]
    for j in range(QUERIES if n < 50_000 else QUERIES // 4):
        ordered = j % 10 == 9; q = (a.in_order() if ordered else a.query()) if j else f'SELECT k, {cols} FROM $T'; q = as_text(duck, q) if odd else q; ask = lambda db, place: rows_of(db, q.replace('$T', place).replace('$B', f'(SELECT k, {cols} FROM {place})')); want = ask(duck, 'base')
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
            less = lambda x, y: x if isinstance(x, str) else f'{len(x)} rows, such as ' + str(list(collections.Counter(x) - collections.Counter([] if isinstance(y, str) else y))[:3])[:600]
            print(f'WRONG seed {seed} {l.name}: {q}\n  expected: {less(want, got)}\n  {l.name}: {less(got, want)}\n  made by ' + '\n    '.join(x[:700] for x in l.how), flush=True)
    for l in all: l.db.close()
    shutil.rmtree(work); return bad


# What a word is for `hasToken`, which DuckDB doesn't have.
TOKEN = r"create macro hasToken(s, w) as list_contains(string_split_regex(lower(s), '[^\p{L}\p{N}\p{M}]+'), lower(w))"
QUERIES = 60; counts = {'queries': 0, 'refused': 0, 'compared': 0}; unlike = collections.Counter(); bad = 0
for seed in range(SEED, SEED + ROUNDS):
    bad += round_of(seed)
    if (seed - SEED) % 10 == 9: print(f'to {seed}: {counts}', flush=True)
if unlike: print('refused by one engine only:', dict(unlike))
print(f'{ROUNDS} rounds, {counts["queries"]} queries ({counts["refused"]} refused), {counts["compared"]} comparisons, {bad} wrong'); sys.exit(bad > 0)
