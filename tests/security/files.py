"""files.py ICEBLOOD [CASE...]: small files that stand for endless work or memory, and unusual ones that are right."""
import json, os, shutil, struct, subprocess, sys, tempfile, time, zlib
import pyarrow as pa, pyarrow.parquet as pq

B = os.path.abspath(sys.argv[1]); only = sys.argv[2:]
D = os.path.join(os.environ.get('ICEBLOOD_TESTS') or tempfile.mkdtemp(prefix='iceblood-files-'), 'hostile').replace('\\', '/')
os.makedirs(D, exist_ok=True)
SECONDS, MEGABYTES = 10, 700
failed = []

def limits():
    # Should a check be lost, this keeps the machine that runs the tests alive.
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))

def run(sql):
    """The exit code, or None if it ran too long, what was printed, and the megabytes it took, or 0 where that isn't known."""
    a = [B, '--no-init', '--workers', '2', '--cache-memory', '64', '--memory', '256', '--folder', D, sql]
    with tempfile.TemporaryFile() as out:
        p = subprocess.Popen(a, stdout=out, stderr=out, preexec_fn=limits if sys.platform == 'linux' else None)
        code, memory, end = None, 0, time.time() + SECONDS
        while code is None and time.time() < end:
            time.sleep(0.005)
            if not hasattr(os, 'wait4'): code = p.poll(); continue
            pid, status, used = os.wait4(p.pid, os.WNOHANG)
            if pid: code, memory = os.waitstatus_to_exitcode(status), used.ru_maxrss >> (20 if sys.platform == 'darwin' else 10)
        if code is None: p.kill(); p.wait()
        else: p.returncode = code
        out.seek(0)
        return code, out.read().decode('utf-8', 'replace'), memory

def check(name, sql, want, size, answer=None, most=MEGABYTES):
    """Runs `sql`, which must fail with `want` in its message, or for having too much memory, or give `answer`."""
    if only and name.split(':')[0] not in only: return
    start = time.time()
    code, text, memory = run(sql)
    if code is None: wrong = f'still ran after {SECONDS} s'
    elif memory > most: wrong = f'took {memory} MB'
    elif answer is not None: wrong = '' if code == 0 and text.split('\n')[1].strip() == answer else f'gave {text[:300]!r}, not {answer!r}'
    else: wrong = '' if code == 1 and (want in text or 'out of memory:' in text) else f'exit {code}: {text[:300]!r}, not {want!r}'
    print(f'{"FAILED" if wrong else "ok"} {name} ({size:,} bytes), {time.time() - start:.1f} s, {memory} MB {wrong}')
    if wrong: failed.append(name)

def put(name, b):
    path = f'{D}/{name}'
    with open(path, 'wb') as f: f.write(b)
    return path

# ---- Avro, and Iceberg tables around one file ----

def zigzag(n):
    n = n << 1 if n >= 0 else (-n << 1) - 1
    return varint(n)

def varint(n):
    b = b''
    while n > 127: b += bytes([n & 127 | 128]); n >>= 7
    return b + bytes([n])

def run_of(x):
    x = x.encode() if isinstance(x, str) else x
    return zigzag(len(x)) + x

def avro(schema, blocks, meta={}):
    head = {'avro.schema': json.dumps(schema), 'avro.codec': 'null', **meta}
    b = b'Obj\x01' + zigzag(len(head)) + b''.join(run_of(k) + run_of(v) for k, v in head.items()) + b'\0' + b'S' * 16
    return b + b''.join(zigzag(n) + run_of(d) + b'S' * 16 for n, d in blocks)

def field(name, typ, id): return {'name': name, 'type': typ, 'field-id': id}
def record(name, fields): return {'type': 'record', 'name': name, 'fields': fields}

LONG = [{'id': 1, 'name': 'i', 'required': False, 'type': 'long'}]
FILE = [('content', 'int', 134), ('file_path', 'string', 100), ('file_format', 'string', 101), ('record_count', 'long', 103), ('file_size_in_bytes', 'long', 104),
        ('referenced_data_file', 'string', 143), ('content_offset', 'long', 144), ('content_size_in_bytes', 'long', 145)]
LISTED = [('manifest_path', 'string', 500), ('manifest_length', 'long', 501), ('partition_spec_id', 'int', 502), ('content', 'int', 517), ('sequence_number', 'long', 515),
          ('added_files_count', 'int', 504), ('existing_files_count', 'int', 505), ('added_rows_count', 'long', 512), ('existing_rows_count', 'long', 513)]

def entry(path, form, rows, content=0, about='', at=0, size=0):
    return (content, path, form, rows, os.path.getsize(path) if os.path.exists(path) else 9, about, at, size)

def packed(row): return b''.join(run_of(x) if isinstance(x, str) else zigzag(x) for x in row)

def manifest(entries, more=None, body=b''):
    """A manifest with `entries`, in whose files comes one field of type `more` with the bytes `body`."""
    fs = [field(*f) for f in FILE] + ([field('more', more[0], more[1])] if more else [])
    return avro(record('entry', [field('status', 'int', 0), field('data_file', record('file', fs), 2)]), [(len(entries), b''.join(zigzag(1) + packed(e) + body for e in entries))])

def table(name, fields=LONG, data=(), deletes=(), first=None, listed=None):
    d = f'{D}/{name}'
    os.makedirs(d + '/metadata', exist_ok=True)
    rows = []
    for k, es in enumerate([data, deletes]):
        if not es and not (k == 0 and first): continue
        b = first if k == 0 and first else manifest(es)
        rows.append((put(f'{name}/metadata/m{k}.avro', b), len(b), 0, k, 1, max(1, len(es)), 0, 1000, 0))
    put(f'{name}/metadata/snap.avro', listed or avro(record('listed', [field(*f) for f in LISTED]), [(len(rows), b''.join(packed(r) for r in rows))]))
    schema = {'type': 'struct', 'schema-id': 0, 'fields': fields}
    names = json.dumps([{'field-id': f['id'], 'names': [f['name']]} for f in fields])
    doc = {'format-version': 3, 'table-uuid': '7ce3b1db-13b8-49b8-85b7-6ae607c09d87', 'location': d, 'last-sequence-number': 1, 'last-updated-ms': 1, 'last-column-id': 9, 'current-schema-id': 0,
           'schemas': [schema], 'default-spec-id': 0, 'partition-specs': [{'spec-id': 0, 'fields': []}], 'last-partition-id': 999, 'default-sort-order-id': 0, 'sort-orders': [{'order-id': 0, 'fields': []}],
           'properties': {'schema.name-mapping.default': names}, 'current-snapshot-id': 1, 'next-row-id': 0,
           'snapshots': [{'sequence-number': 1, 'snapshot-id': 1, 'timestamp-ms': 1, 'summary': {'operation': 'append'}, 'manifest-list': d + '/metadata/snap.avro', 'schema-id': 0}]}
    put(f'{name}/metadata/v1.metadata.json', json.dumps(doc).encode())
    put(f'{name}/metadata/version-hint.text', b'1')
    return sum(os.path.getsize(f'{d}/metadata/{f}') for f in os.listdir(d + '/metadata'))

def doubled(depth, leaf):
    """Types that each hold the one before twice."""
    return [field('r0', record('R0', [field('a', leaf, 900)]), 900)] + [field(f'r{k}', record(f'R{k}', [field('a', f'R{k-1}', 901), field('b', f'R{k-1}', 902)]), 903) for k in range(1, depth)]

def manifests():
    n = table('nullids', first=manifest([entry('/x', 'PARQUET', 1)], ({'type': 'array', 'items': 'null'}, 135), zigzag(1 << 40) + b'\0'))
    check('nullids: a list of 2^40 nulls', 'SELECT count(i) FROM nullids', 'is corrupt: ', n)
    n = table('blankrows', listed=avro(record('m', []), [(1 << 50, b'')]))
    check('blankrows: 2^50 records of no bytes', 'SELECT count(i) FROM blankrows', 'is corrupt: ', n)
    n = table('rowsum', listed=avro(record('m', []), [((1 << 63) - 1, b'')] * 3))
    check('rowsum: counts of records that overflow', 'SELECT count(i) FROM rowsum', 'is corrupt: ', n)
    n = table('doubled', first=manifest([entry('/no/such/file', 'PARQUET', 1)], (record('L', doubled(55, 'null')), 999)))
    check('doubled: 2^55 nulls in a manifest', 'SELECT count(i) FROM doubled', "can't read /no/such/file", n)

def deletes():
    pq.write_table(pa.table({'i': pa.array(range(1000), pa.int64())}), f'{D}/d.parquet')
    def vector(runs):
        n = len(runs)
        kinds = b'\xff' * ((n + 7) // 8)
        head = struct.pack('<I', 12347 | (n - 1) << 16) + kinds + b''.join(struct.pack('<HH', k, b - a) for k, (a, b) in enumerate(runs))
        if n >= 4: head += b''.join(struct.pack('<I', len(head) + 4 * n + 6 * k) for k in range(n))
        body = bytes.fromhex('d1d33964') + struct.pack('<QI', 1, 0) + head + b''.join(struct.pack('<HHH', 1, a, b - a) for a, b in runs)
        return struct.pack('>I', len(body)) + body + struct.pack('>I', zlib.crc32(body))
    for name, runs, answer in [('dv', [(0, 65535)] * 5000, None), ('dvgood', [(10, 999)], '45')]:
        n = vector_table(name, f'{D}/d.parquet', 1000, runs, vector)
        check(f'{name}: runs of {sum(b - a + 1 for a, b in runs):,} deleted rows of 1,000', f'SELECT sum(i) FROM {name}', 'more positions than rows', n, answer)
    # 78 million deleted rows in 24 KB.
    k = 1200
    p = f'{D}/ones.parquet'
    ones = pa.table({'i': pa.repeat(pa.scalar(1, pa.int64()), 50 << 16)})
    with pq.ParquetWriter(p, ones.schema) as w:
        for _ in range(k // 50): w.write_table(ones)
    n = vector_table('dvlarge', p, k << 16, [(0, 65534)] * k, vector)
    answer = f"{D}/ones.parquet,{k * 65535},0,{((k - 1) << 16) + 65534},{65535 * (k * (k - 1) // 2 << 16) + k * (65534 * 65535 // 2)}"
    check(f'dvlarge: position_deletes, {k * 65535:,} rows', 'SELECT file_path, count(*), min(pos), max(pos), sum(pos) FROM dvlarge.position_deletes GROUP BY 1', None, n, answer)
    for what in ['sum(i)', 'count(*)']: check(f'dvlarge: {what} without {k * 65535:,} deleted rows', f'SELECT {what} FROM dvlarge', None, n, str(k))

def vector_table(name, path, rows, runs, vector):
    """A table of the one file at `path`, whose vector deletes the stretch `runs[k]` of rows `k << 16` on. Returns the vector file's size."""
    v = vector(runs)
    foot = json.dumps({'blobs': [{'type': 'deletion-vector-v1', 'fields': [], 'snapshot-id': -1, 'sequence-number': -1, 'offset': 4, 'length': len(v), 'properties': {'referenced-data-file': path, 'cardinality': '1'}}]}).encode()
    q = put(f'{name}.puffin', b'PFA1' + v + b'PFA1' + foot + struct.pack('<II', len(foot), 0) + b'PFA1')
    table(name, data=[entry(path, 'PARQUET', rows)], deletes=[entry(q, 'PUFFIN', sum(b - a + 1 for a, b in runs), 1, path, 4, len(v))])
    return os.path.getsize(q)

def avro_files():
    def one(name, what, b, want, answer=None):
        p = put(name + '.avro', b)
        table(name, data=[entry(p, 'AVRO', 1)])
        check(f'{name}: {what}', f'SELECT sum(i) FROM {name}', want, len(b), answer)
    one('avrotwice', '2^28 columns', avro(record('row', [field('i', 'long', 1)] + doubled(28, 'long')), [(1, zigzag(5))]), 'a schema this large')
    one('avrorows', 'counts of rows that overflow', avro(record('row', [field('i', 'long', 1)]), [((1 << 63) - 1, b'\0')] * 3), 'more rows than bytes')
    chain = record('row', [field('i', 'long', 1), field('u', ['int', 'string', record('n', [field('next', ['null', 'n'], 3)])], 2)])
    one('avrodeep', 'a value 3 million deep', avro(chain, [(1, zigzag(5) + zigzag(2) + b'\2' * 3_000_000 + b'\0')]), 'nested too deep')
    one('avrochain', 'a value 100 deep', avro(chain, [(1, zigzag(5) + zigzag(2) + b'\2' * 100 + b'\0')]), None, '5')

# ---- Variants ----

def variants():
    def write(name, value):
        st = pa.StructArray.from_arrays([pa.array([b'\x01\0\0'], pa.binary()), pa.array([value], pa.binary())], ['metadata', 'value'])
        p = f'{D}/{name}.parquet'
        pq.write_table(pa.table({'i': pa.array([1], pa.int64()), 'v': st}), p)
        table(name, LONG + [{'id': 2, 'name': 'v', 'required': False, 'type': 'variant'}], [entry(p, 'PARQUET', 1)])
        return os.path.getsize(p)
    v = b'\0'
    for _ in range(60): v = b'\x07\2' + struct.pack('<HHH', 0, 0, len(v)) + v
    check('variant: 2^60 entries that share their bytes', 'SELECT v FROM variant', 'InvalidPage', write('variant', v))
    # [1, 2] whose second entry comes first.
    n = write('variantgood', bytes([3, 2, 2, 0, 4, 12, 2, 12, 1]))
    check('variantgood: entries in another order', 'SELECT v FROM variantgood', None, n, '"[1, 2]"')

# ---- Parquet ----

class I32(int): pass

def thrift(fields):
    """A struct of numbers, of 32 bits where they are I32, bytes, text, lists and structs."""
    b, last = b'', 0
    for i, v in sorted(fields.items()):
        b += bytes([i - last << 4 | kind(v)]) + plain(v)
        last = i
    return b + b'\0'

def kind(v): return 5 if isinstance(v, I32) else 6 if isinstance(v, int) else 8 if isinstance(v, (bytes, str)) else 9 if isinstance(v, list) else 12

def plain(v):
    if isinstance(v, int): return zigzag(v)
    if isinstance(v, str): v = v.encode()
    if isinstance(v, bytes): return varint(len(v)) + v
    if isinstance(v, dict): return thrift(v)
    return (bytes([len(v) << 4 | kind(v[0])]) if len(v) < 15 else bytes([0xf0 | kind(v[0])]) + varint(len(v))) + b''.join(plain(x) for x in v)

def chunk(typ, at, size, values, encoding=0, stats=None, codec=0):
    m = {1: I32(typ), 2: [I32(encoding)], 3: ['c'], 4: I32(codec), 5: values, 6: size, 7: size, 9: at}
    if stats: m[12] = stats
    return {2: 0, 3: m}

def parquet(name, schema, groups, rows, body=b'x' * 30):
    foot = thrift({1: I32(1), 2: schema, 3: rows, 4: groups})
    p = put(name, b'PAR1' + body + foot + struct.pack('<I', len(foot)) + b'PAR1')
    return p, os.path.getsize(p)

def group(n, name='root', repeats=None): return {4: name, 5: I32(n), **({3: I32(repeats)} if repeats is not None else {})}
def leaf(name, typ=2, repeats=0): return {1: I32(typ), 3: I32(repeats), 4: name}
def page(n, encoding, b, unpacked=None): return thrift({1: I32(0), 2: I32(len(b) if unpacked is None else unpacked), 3: I32(len(b)), 5: {1: I32(n), 2: I32(encoding), 3: I32(3), 4: I32(3)}}) + b

def zeros(mib):
    """A Zstandard frame of blocks that each repeat a zero 131,072 times."""
    return bytes.fromhex('28b52ffd0050') + b''.join(((k == mib * 8 - 1) | 1 << 1 | 131072 << 3).to_bytes(3, 'little') + b'\0' for k in range(mib * 8))

def zstd():
    # Pages may have up to 2 GiB, so what they claim must fit both what is there and the memory for large pages.
    for name, what, columns, mib, claim, want, most in [('claim', '40 bytes that claim 1 GB', 1, 0, 1_000_000_000, 'InvalidPage', MEGABYTES),
            ('zeros', 'a page of 1.5 GB', 1, 1536, None, 'PageMemory', MEGABYTES), ('wide', '16 pages of 200 MB', 16, 200, None, 'PageMemory', 1600),
            ('zerosgood', 'a page of 100 MB', 1, 100, None, None, MEGABYTES)]:
        rows = max(1, mib << 18)
        b = page(rows, 0, zeros(mib) if mib else bytes(40), claim or mib << 20)
        schema = [group(columns)] + [leaf(f'c{c}', 6) for c in range(columns)]
        p, n = parquet(name + '.parquet', schema, [{1: [chunk(6, 4 + c * len(b), len(b), rows, codec=6) for c in range(columns)], 2: 10, 3: rows}], rows, b * columns)
        check(f'{name}: {what}', 'SELECT ' + ', '.join(f"count(nullif(c{c}, 'a'))" for c in range(columns)) + f" FROM '{p}'", want, n, None if want else str(rows), most)

def parquets():
    for rows, k in [(1 << 35, 1), ((1 << 63) - 1, 3)]:
        p, n = parquet(f'rows{k}.parquet', [group(1), leaf('i')], [{1: [chunk(2, 4, 10, 1)], 2: 10, 3: rows}] * k, min(rows * k, (1 << 63) - 1))
        for what in ['count(*)', 'sum(i)']: check(f'rows{k}: {what} of {k} times {rows:,} rows', f"SELECT {what} FROM '{p}'", 'SizeLimit', n)
    p, n = parquet('nulls.parquet', [group(1), leaf('i', repeats=1)], [{1: [chunk(2, 4, 10, 1, stats={3: (1 << 63) - 1})], 2: 10, 3: 1}] * 3, 3)
    check('nulls: counts of nulls that overflow', f"SELECT count(i) FROM '{p}'", 'Error.', n)
    # A string of 60,000 bytes and then 22,016 times the same.
    count, long = 22_017, 60_000
    def deltas(first, second):
        step, rest = second - first, (count - 1) // 128 - 1
        low = min(0, step)
        bits = sum((-low if k else step - low) << (17 * k) for k in range(32)).to_bytes(68, 'little')
        bits += sum(-low << (17 * k) for k in range(32)).to_bytes(68, 'little') * 3
        return varint(128) + varint(4) + varint(count) + zigzag(first) + zigzag(low) + b'\x11' * 4 + bits + (b'\0' * 5) * rest
    b = page(count, 7, deltas(0, long) + deltas(long, 0) + b'A' * long)
    p, n = parquet('delta.parquet', [group(1), leaf('s', 6)], [{1: [chunk(6, 4, len(b), count, 7)], 2: len(b), 3: count}], count, b)
    check('delta: strings that repeat the one before, 1.3 GB', f"SELECT max(s) FROM '{p}'", 'PageMemory', n)
    zstd()
    deep = [group(1)]
    for _ in range(30_000): deep.append(group(1, 'a', 1))
    p, n = parquet('deep.parquet', deep + [leaf('i')], [{1: [chunk(2, 4, 10, 1)], 2: 10, 3: 1}], 1)
    check('deep: 30,000 structs in one another', f"SELECT count(*) FROM '{p}'", 'nested this deep', n)
    # Lists that are all null, from two runs of levels a page. Each column would take 256 MB at once.
    count, wide = 4_000_000, 12
    runs = varint(count << 1) + b'\0'
    b = page(count, 0, (struct.pack('<I', len(runs)) + runs) * 2)
    schema = [group(wide)]
    for c in range(wide): schema += [{3: I32(1), 4: f'a{c}', 5: I32(1), 6: I32(3)}, group(1, 'list', 2), leaf('element', repeats=1)]
    p, n = parquet('lists.parquet', schema, [{1: [chunk(2, 4 + c * len(b), len(b), count) for c in range(wide)], 2: 10, 3: count}], count, b * wide)
    check(f'lists: {wide} columns of {count:,} nulls', 'SELECT ' + ', '.join(f'count(a{c})' for c in range(wide)) + f" FROM '{p}'", None, n, ','.join(['0'] * wide))
    # The same pages with something in them.
    rows = [None if i % 7 == 0 else [] if i % 5 == 0 else [i, None, i + 1][:i % 4] for i in range(700_000)]
    t = pa.table({'l': pa.array(rows, pa.list_(pa.int64()))})
    pq.write_table(t, f'{D}/listsgood.parquet', data_page_size=1 << 30, row_group_size=1 << 30, use_dictionary=False, write_batch_size=1 << 20)
    want = f"{sum(r is not None for r in rows)},{sum(len(r) for r in rows if r)},{sum(x for r in rows if r for x in r if x is not None)}"
    check('listsgood: a page of a million entries', f"SELECT count(l), sum(len(l)), sum(list_sum(l)) FROM '{D}/listsgood.parquet'", None, os.path.getsize(f'{D}/listsgood.parquet'), want)

# ---- ORC ----

def message(fields): return b''.join(varint(i << 3) + varint(v) if isinstance(v, int) else varint(i << 3 | 2) + varint(len(v)) + v for i, v in fields)

def orcs():
    def one(name, what, foot, want, codec=0, body=b'x' * 40):
        end = message([(1, len(foot)), (2, codec), (3, 64 << 20), (4, b'\0\x0c'), (5, 0), (6, 6), (8000, b'ORC')])
        p = put(name + '.orc', b'ORC' + body + foot + end + bytes([len(end)]))
        table(name, data=[entry(p, 'ORC', 1)])
        check(f'{name}: {what}', f'SELECT sum(i) FROM {name}', want, os.path.getsize(p))
    types = [(4, message([(1, 12), (2, 1), (3, b'i')])), (4, message([(1, 4)]))]
    about = message([(1, message([(1, 1), (2, 1), (3, 10)])), (2, message([(1, 0)])), (2, message([(1, 2)]))])
    stripe = message([(1, 3), (2, 0), (3, 20), (4, len(about)), (5, 100)])
    one('orcstride', 'an index entry of 2^64 rows', message([(3, stripe)] + types + [(6, 100), (8, (1 << 64) - 1)]), 'the rows of an index entry', body=b'x' * 20 + about)
    one('orctwice', '2^15 columns in 3,000 stripes', message([(3, b'')] * 3000 + [(4, message([(1, 12), (2, k + 1), (2, k + 1)])) for k in range(15)] + [(4, message([(1, 4)]))]), "a type's parts")
    z = pa.Codec('zstd').compress(b'\0' * (64 << 20)).to_pybytes()
    one('orcfoot', 'a footer that unpacks to 2.5 GB', (struct.pack('<I', len(z) << 1)[:3] + z) * 40, 'Corrupt', 5)

# ---- Text ----

def texts():
    z = zlib.compressobj(9, wbits=31)
    b = b''.join(z.compress(b' ' * (1 << 20)) for _ in range(1000)) + z.flush()
    for form, name in [('json', 'packed.json.gz'), ('csv', 'packed.csv.gz')]: check(f'{form}gz: 1 GB of spaces', f"SELECT count(*) FROM read_{form}('{put(name, b)}')", 'unpacks to more than', len(b))

for f in [manifests, deletes, avro_files, variants, parquets, orcs, texts]: f()
if not os.environ.get('ICEBLOOD_TESTS'): shutil.rmtree(os.path.dirname(D), ignore_errors=True)
print(f'{len(failed)} failed: {", ".join(failed)}' if failed else 'all refused or read')
sys.exit(1 if failed else 0)
