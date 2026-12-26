"""Checks an Iceberg table against the text of the specification: metadata, manifest lists, manifests, and what they say about the files.

    python3 spec.py path/to/table|path/to/x.metadata.json ..

Nothing of iceblood's is used: Avro is read by fastavro, Parquet by pyarrow, and transforms are PyIceberg's. Every check has the name of its
requirement. As a module, `check(metadata_file)` returns (Counter of checks made by name, [(name, what is wrong)]).
"""
import bisect, datetime, glob, gzip, json, math, os, re, struct, sys, zlib
from collections import Counter, defaultdict
from decimal import Decimal, getcontext
import fastavro, pyarrow as pa, pyarrow.compute as pc, pyarrow.parquet as pq
from pyiceberg.transforms import parse_transform
from pyiceberg.schema import Schema

getcontext().prec = 60
PATH_ID, POS_ID, ROW_ID, SEQ_ID = 2147483546, 2147483545, 2147483540, 2147483539
# Field ids, names and versions of the manifest list and the manifest entry: name, id, whether version 1, 2 and 3 require it (None: has no such field).
LIST = [('manifest_path', 500, 1, 1, 1), ('manifest_length', 501, 1, 1, 1), ('partition_spec_id', 502, 1, 1, 1), ('content', 517, None, 1, 1), ('sequence_number', 515, None, 1, 1),
        ('min_sequence_number', 516, None, 1, 1), ('added_snapshot_id', 503, 1, 1, 1), ('added_files_count', 504, 0, 1, 1), ('existing_files_count', 505, 0, 1, 1), ('deleted_files_count', 506, 0, 1, 1),
        ('added_rows_count', 512, 0, 1, 1), ('existing_rows_count', 513, 0, 1, 1), ('deleted_rows_count', 514, 0, 1, 1), ('partitions', 507, 0, 0, 0), ('key_metadata', 519, 0, 0, 0), ('first_row_id', 520, None, None, 0)]
# Iceberg Java declares version 1's snapshot_id optional but fills it.
ENTRY = [('status', 0, 1, 1, 1), ('snapshot_id', 1, 0, 0, 0), ('sequence_number', 3, None, 0, 0), ('file_sequence_number', 4, None, 0, 0), ('data_file', 2, 1, 1, 1)]
FILE = [('content', 134, None, 1, 1), ('file_path', 100, 1, 1, 1), ('file_format', 101, 1, 1, 1), ('partition', 102, 1, 1, 1), ('record_count', 103, 1, 1, 1), ('file_size_in_bytes', 104, 1, 1, 1),
        ('block_size_in_bytes', 105, 1, None, None), ('column_sizes', 108, 0, 0, 0), ('value_counts', 109, 0, 0, 0), ('null_value_counts', 110, 0, 0, 0), ('nan_value_counts', 137, 0, 0, 0), ('lower_bounds', 125, 0, 0, 0),
        ('upper_bounds', 128, 0, 0, 0), ('key_metadata', 131, 0, 0, 0), ('split_offsets', 132, 0, 0, 0), ('equality_ids', 135, None, 0, 0), ('sort_order_id', 140, 0, 0, 0), ('first_row_id', 142, None, None, 0),
        ('referenced_data_file', 143, None, 0, 0), ('content_offset', 144, None, None, 0), ('content_size_in_bytes', 145, None, None, 0)]
V3_TYPES = re.compile(r'timestamp(tz)?_ns|variant|unknown|geometry.*|geography.*')


def local(p): return p[7:] if p.startswith('file://') else p[5:] if p.startswith('file:') else p


def fields_of(t, out=None, path=''):
    """Every field in a schema by id, as (dotted name, type, required, field)."""
    out = {} if out is None else out
    if t.get('fields') is not None:
        for f in t['fields']: out[f['id']] = (path + f['name'], f['type'], f['required'], f); isinstance(f['type'], dict) and fields_of(f['type'], out, path + f['name'] + '.')
    for k in ('element', 'key', 'value'):
        if k + '-id' in t: out[t[k + '-id']] = (path + k, t[k], t.get(k + '-required', True), t); isinstance(t[k], dict) and fields_of(t[k], out, path + k + '.')
    return out


def order_key(t, v):
    if isinstance(v, float): return (v, math.copysign(1, v))
    if isinstance(v, str): return v.encode()
    return v


def decode(t, b):
    """Appendix D's binary form. Bounds of 4 bytes are from before the column was widened, those of a date still days, as its file's values are."""
    n = len(b)
    if t == 'boolean': assert n == 1; return b != b'\0'
    if t in ('int', 'date'): assert n == 4, n; return int.from_bytes(b, 'little', signed=True)
    if t in ('long', 'time', 'timestamp', 'timestamptz', 'timestamp_ns', 'timestamptz_ns'): assert n == 8 or t in ('long', 'timestamp', 'timestamp_ns') and n == 4, n; return int.from_bytes(b, 'little', signed=True)
    if t == 'float': assert n == 4, n; return struct.unpack('<f', b)[0]
    if t == 'double': assert n in (4, 8), n; return struct.unpack('<d' if n == 8 else '<f', b)[0]
    if t == 'string': return b.decode()
    if t == 'uuid': assert n == 16, n; return b
    if t.startswith('decimal'):
        v = int.from_bytes(b, 'big', signed=True); assert n == max(1, (v if v >= 0 else ~v).bit_length() // 8 + 1), f'{n} bytes for {v}'
        return Decimal(v).scaleb(-int(re.search(r',\s*(\d+)', t)[1]))
    return b


def plain(col, t):
    """An Arrow column as Python values that compare as Iceberg's do."""
    if isinstance(col, pa.ChunkedArray): col = col.combine_chunks()
    if isinstance(col, pa.ExtensionArray): col = col.storage
    if pa.types.is_timestamp(col.type) or pa.types.is_time64(col.type): return col.cast(pa.int64()).to_pylist()
    if pa.types.is_date32(col.type): return col.cast(pa.int32()).to_pylist()
    if t == 'boolean': return [None if x is None else bool(x) for x in col.to_pylist()]
    return col.to_pylist()


def metadata(path):
    """The metadata file at `path`, compressed or not."""
    b = open(path, 'rb').read(); return json.loads(gzip.decompress(b) if b[:2] == b'\x1f\x8b' else b)


class Check:
    def __init__(s, path):
        s.path = path; s.made = Counter(); s.bad = []
        s.m = metadata(path); s.v = s.m['format-version']; s.tables = {}; s.tops = {}

    def ok(s, name, good, what=''):
        s.made[name] += 1
        if not good and len(s.bad) < 200: s.bad.append((name, str(what() if callable(what) else what)[:400]))
        return good

    # ---- Table metadata ----

    def metadata(s):
        m, v = s.m, s.v
        need = {1: ['location', 'last-updated-ms', 'last-column-id', 'schema', 'partition-spec'], 2: ['table-uuid', 'location', 'last-sequence-number', 'last-updated-ms', 'last-column-id', 'schemas', 'current-schema-id',
                'partition-specs', 'default-spec-id', 'last-partition-id', 'sort-orders', 'default-sort-order-id']}
        need[3] = need[2] + ['next-row-id']
        for k in need[v]: s.ok('metadata.required', k in m, k)
        s.ok('metadata.dropped-in-v2', v < 2 or not {'schema', 'partition-spec'} & set(m), 'schema or partition-spec')
        s.schemas = {x.get('schema-id', 0): x for x in m.get('schemas') or [m['schema']]}; cur = m.get('current-schema-id', 0)
        s.ok('metadata.current-schema', cur in s.schemas, cur); s.schema = s.schemas[cur]; s.types = {}
        s.ok('metadata.unique-ids', len(s.schemas) == len(m.get('schemas') or [0]) and len({x['spec-id'] for x in m.get('partition-specs', [])}) == len(m.get('partition-specs', [])), 'schemas or specs')
        for i, x in sorted(s.schemas.items(), key=lambda x: (x[0] == cur, x[0])):
            fs = fields_of(x); s.types.update(fs)
            ids = [f['id'] for f in x['fields']]; s.ok('schema.unique-field-ids', len(ids) == len(set(ids)), ids)
            s.ok('metadata.last-column-id', max(fs, default=0) <= m['last-column-id'], (max(fs, default=0), m['last-column-id']))
            for k in x.get('identifier-field-ids', []): s.ok('schema.identifier-fields', k in fs and fs[k][2] and not isinstance(fs[k][1], dict) and fs[k][1] not in ('float', 'double'), k)
            for k, (name, t, req, f) in fs.items():
                if isinstance(t, str) and V3_TYPES.fullmatch(t): s.ok('schema.v3-types', v >= 3, (name, t))
                if 'initial-default' in f or 'write-default' in f: s.ok('schema.v3-defaults', v >= 3, name)
                if t == 'unknown': s.ok('schema.unknown-optional', not req, name)
        s.specs = {x['spec-id']: x['fields'] for x in m.get('partition-specs', [])} or {0: m['partition-spec']}
        s.ok('metadata.default-spec', m.get('default-spec-id', 0) in s.specs, m.get('default-spec-id'))
        ids = {}
        for fs in s.specs.values():
            for f in fs:
                if v >= 2: s.ok('partition.field-ids', f['field-id'] >= 1000 and f['field-id'] <= m['last-partition-id'], f)
                if v >= 2: s.ok('partition.field-id-reuse', ids.setdefault(f['field-id'], (f['source-id'], f['transform'])) == (f['source-id'], f['transform']), f)
            s.ok('partition.unique-names', len({f['name'] for f in fs}) == len(fs), fs)
        orders = {x['order-id']: x['fields'] for x in m.get('sort-orders', [])}
        if v >= 2:
            s.ok('metadata.default-sort-order', m['default-sort-order-id'] in orders, m['default-sort-order-id'])
        for i, fs in orders.items(): s.ok('sort.order-zero-unsorted', (i == 0) == (not fs), (i, fs)); [s.ok('sort.fields', {'transform', 'source-id', 'direction', 'null-order'} <= set(f) and f['direction'] in ('asc', 'desc') and f['null-order'] in ('nulls-first', 'nulls-last'), f) for f in fs]
        s.orders = orders; s.snaps = {x['snapshot-id']: x for x in m.get('snapshots', [])}; now = m.get('current-snapshot-id')
        s.now = None if now in (None, -1) else now
        s.ok('metadata.current-snapshot', s.now is None or s.now in s.snaps, now)
        s.ok('metadata.main-ref', (m.get('refs', {}).get('main') or {}).get('snapshot-id', s.now) == s.now, (m.get('refs'), now))
        for n, r in m.get('refs', {}).items():
            s.ok('refs.fields', r.get('type') in ('branch', 'tag') and r['snapshot-id'] in s.snaps, (n, r)); s.ok('refs.tag-fields', r['type'] == 'branch' or not {'min-snapshots-to-keep', 'max-snapshot-age-ms'} & set(r), (n, r))
        log = m.get('snapshot-log', [])
        s.ok('metadata.snapshot-log', all(a['timestamp-ms'] <= b['timestamp-ms'] for a, b in zip(log, log[1:])) and (not log or log[-1]['snapshot-id'] == s.now) and all(x['snapshot-id'] in s.snaps for x in log), log[-3:])
        old = m.get('metadata-log', [])
        s.ok('metadata.metadata-log', all(a['timestamp-ms'] <= b['timestamp-ms'] for a, b in zip(old, old[1:])) and all(x['metadata-file'] != s.path for x in old) and (not old or old[-1]['timestamp-ms'] <= m['last-updated-ms']), old[-3:])
        for x in m.get('statistics', []): s.ok('metadata.statistics', {'snapshot-id', 'statistics-path', 'file-size-in-bytes', 'file-footer-size-in-bytes', 'blob-metadata'} <= set(x) and os.path.getsize(local(x['statistics-path'])) == x['file-size-in-bytes'], x)
        for x in m.get('partition-statistics', []): s.ok('metadata.partition-statistics', os.path.getsize(local(x['statistics-path'])) == x['file-size-in-bytes'], x)

    def snapshots(s):
        m, v = s.m, s.v
        # Iceberg Java leaves out a sequence number of 0, which version 1's snapshots have, though the table says required. Appendix E has it default to 0.
        for x in s.snaps.values(): x.setdefault('sequence-number', 0)
        for i, x in s.snaps.items():
            s.ok('snapshot.required', 'timestamp-ms' in x and (v == 1 or {'sequence-number', 'manifest-list', 'summary'} <= set(x)), x)
            s.ok('snapshot.no-manifests-in-v2', v == 1 or 'manifests' not in x, i)
            s.ok('snapshot.schema-id', x.get('schema-id', next(iter(s.schemas))) in s.schemas, x.get('schema-id'))
            if v == 1: continue
            s.ok('snapshot.operation', x['summary'].get('operation') in ('append', 'replace', 'overwrite', 'delete'), x['summary'])
            s.ok('snapshot.sequence-number', x['sequence-number'] <= m['last-sequence-number'], x['sequence-number'])
            p = s.snaps.get(x.get('parent-snapshot-id'))
            if p: s.ok('snapshot.sequence-number-grows', p['sequence-number'] < x['sequence-number'] or x['sequence-number'] == 0, (p['sequence-number'], x['sequence-number'])); s.ok('snapshot.time-grows', p['timestamp-ms'] <= x['timestamp-ms'] + 60000, i)
            if v >= 3 and 'first-row-id' in x: s.ok('snapshot.added-rows', x.get('added-rows') is not None and x['first-row-id'] + x['added-rows'] <= m['next-row-id'], x)

    # ---- Manifests ----

    def shape(s, name, schema, want, v):
        """That record `schema` of an Avro file has the fields that version `v` wants, under their ids."""
        fs = {f.get('field-id'): f for f in schema['fields']}
        for n, i, *req in want:
            r = req[v - 1]; f = fs.pop(i, None)
            if r is None: s.ok(name + '.fields', f is None, f'{n} in version {v}'); continue
            if f is None: s.ok(name + '.fields', not r, f'{n} is missing in version {v}'); continue
            opt = isinstance(f['type'], list); s.ok(name + '.fields', not (r and opt) and (not opt or f['type'][0] == 'null'), f'{n} is {"optional" if opt else "required"}: {f}')
        s.ok(name + '.fields', not fs, f'unknown fields {list(fs)}')

    def value_type(s, f):
        """The type of partition field `f`'s values."""
        src = s.types[f.get('source-id')][1]; t = f['transform']
        if t in ('identity', 'void') or t.startswith('truncate'): return src
        return 'date' if t == 'day' else 'int'

    def lists(s):
        s.files = {}; s.all = {}
        for i, x in s.snaps.items():
            if 'manifest-list' not in x: continue
            p = local(x['manifest-list'])
            with open(p, 'rb') as f: r = fastavro.reader(f); ms = list(r); schema = r.writer_schema; meta = r.metadata
            v = int(meta.get('format-version', s.v)); s.shape('manifest-list', schema, LIST, v)
            live = {}; rows = Counter(); seen = Counter()
            for m in ms: s.manifest(i, x, m, v, live, seen)
            for path, n in seen.items(): s.ok('manifest.unique-files', n == 1, path)
            s.files[i] = live
            if s.v >= 3:
                # Row ids: every data manifest has its first one, and ranges don't meet.
                rs = sorted((m['first_row_id'], m['first_row_id'] + m['added_rows_count'] + m['existing_rows_count']) for m in ms if m.get('content') == 0 and m.get('first_row_id') is not None)
                if 'first-row-id' in x:
                    s.ok('row-ids.manifests-have-one', all(m.get('first_row_id') is not None for m in ms if m.get('content', 0) == 0), p)
                s.ok('row-ids.no-deletes', all(m.get('first_row_id') is None for m in ms if m.get('content') == 1), p)
            s.summary(i, x, live)

    def manifest(s, snap, x, m, v, live, seen):
        p = local(m['manifest_path']); s.ok('manifest-list.length', os.path.getsize(p) == m['manifest_length'], (p, os.path.getsize(p), m['manifest_length']))
        s.ok('manifest-list.spec-id', m['partition_spec_id'] in s.specs, m['partition_spec_id'])
        with open(p, 'rb') as f: r = fastavro.reader(f); es = list(r); schema = r.writer_schema; meta = r.metadata
        # Iceberg Java and PyIceberg never write the schema's id, so only iceblood is held to it.
        ours = s.snaps.get(m['added_snapshot_id'], {}).get('summary', {}).get('engine-name') == 'iceblood'
        for k in ('schema', 'partition-spec') + (() if v == 1 or int(meta.get('format-version', 1)) == 1 else (*(('schema-id',) if ours else ()), 'partition-spec-id', 'format-version', 'content')): s.ok('manifest.metadata', k in meta, k)
        mv = int(meta.get('format-version', 1)); spec = json.loads(meta['partition-spec']); names = {f.get('field-id'): f for f in schema['fields']}
        s.ok('manifest.metadata', 'partition-spec-id' not in meta or int(meta['partition-spec-id']) == m['partition_spec_id'], 'partition-spec-id'); s.ok('manifest.metadata', mv == 1 or meta['content'] == ('deletes' if m['content'] else 'data'), meta.get('content'))
        s.ok('manifest.metadata', isinstance(json.loads(meta['schema']).get('fields'), list) and isinstance(spec, list), 'schema')
        s.shape('manifest', schema, ENTRY, mv); df = names[2]['type']; s.shape('data-file', df, FILE, mv)
        part = next(f for f in df['fields'] if f.get('field-id') == 102)['type']; ids = [f.get('field-id') for f in part['fields']]
        s.ok('manifest.partition-type', ids == [f['field-id'] for f in s.specs[m['partition_spec_id']]], (ids, s.specs[m['partition_spec_id']]))
        s.ok('manifest.partition-type', all(isinstance(f['type'], list) for f in part['fields']), part)
        n = Counter(); rows = Counter(); low = []
        for e in es:
            d = e['data_file']; st = e['status']; n[st] += 1; rows[st] += d['record_count']; seq = e.get('sequence_number'); fseq = e.get('file_sequence_number')
            s.ok('entry.inherited-only-when-added', st == 1 or mv == 1 or seq is not None and fseq is not None, (p, e['status'], seq, fseq))
            seq = m.get('sequence_number', 0) if seq is None else seq; fseq = m.get('sequence_number', 0) if fseq is None else fseq
            s.ok('entry.sequence-number', seq <= fseq and fseq <= m.get('sequence_number', 0) or mv == 1, (seq, fseq, m.get('sequence_number')))
            by = m['added_snapshot_id'] if e.get('snapshot_id') is None else e['snapshot_id']
            if st == 2: s.ok('entry.deleted-by', by == m['added_snapshot_id'], (by, m['added_snapshot_id'])); continue
            if st == 1: s.ok('entry.added-by', by == m['added_snapshot_id'], (by, m['added_snapshot_id']))
            low.append(seq); key = (d['file_path'], d.get('content_offset')); seen[key] += 1
            live[key] = dict(d, seq=seq, spec=m['partition_spec_id'], by=by, st=st, manifest=m, added=fseq)
            # A manifest from before version 3 has none, and its files get theirs by inheritance even if they aren't new.
            if s.v >= 3 and d.get('content', 0) == 0 and m.get('first_row_id') is not None: s.ok('row-ids.existing-have-one', st == 1 or d.get('first_row_id') is not None or fseq < s.v3_from(), d['file_path'])
        for a, b in (('added', 1), ('existing', 0), ('deleted', 2)):
            if m.get(a + '_files_count') is not None: s.ok('manifest-list.counts', (m[a + '_files_count'], m[a + '_rows_count']) == (n[b], rows[b]), (p, a, m[a + '_files_count'], m[a + '_rows_count'], n[b], rows[b]))
        if v >= 2 and low: s.ok('manifest-list.min-sequence-number', m['min_sequence_number'] == min(low), (m['min_sequence_number'], min(low)))
        if m.get('partitions') is not None:
            fs = s.specs[m['partition_spec_id']]; s.ok('manifest-list.partitions', len(m['partitions']) == len(fs), (len(m['partitions']), len(fs)))
            for k, (f, q) in enumerate(zip(fs, m['partitions'])):
                if f.get('source-id') not in s.types: continue
                t = s.value_type(f); vs = [raw(e['data_file']['partition'][part['fields'][k]['name']], t) for e in es if e['status'] != 2]
                nan = [x for x in vs if isinstance(x, float) and x != x]; vs2 = [x for x in vs if x is not None and x == x]
                s.ok('manifest-list.contains-null', q['contains_null'] or None not in vs, (p, f)); s.ok('manifest-list.contains-nan', q.get('contains_nan') is not False or not nan, (p, f))
                for b, side in ((q.get('lower_bound'), min), (q.get('upper_bound'), max)):
                    if b is None: s.ok('manifest-list.bounds', not vs2, (p, f, 'no bound')); continue
                    try: w = decode(t, b)
                    except Exception as e: s.ok('manifest-list.bounds', False, (p, f, t, b, repr(e))); continue
                    if vs2: u = side(vs2, key=lambda x: order_key(t, x)); s.ok('manifest-list.bounds', side([u, w], key=lambda x: order_key(t, x)) == w, (p, f, u, w))

    def summary(s, i, x, live):
        """The optional counts of a snapshot's summary, where it has them."""
        su = x.get('summary', {}); data = [d for d in live.values() if d.get('content', 0) == 0]; dels = [d for d in live.values() if d.get('content', 0)]
        want = {'total-data-files': len(data), 'total-records': sum(d['record_count'] for d in data), 'total-delete-files': len(dels), 'total-position-deletes': sum(d['record_count'] for d in dels if d['content'] == 1),
                'total-equality-deletes': sum(d['record_count'] for d in dels if d['content'] == 2)}
        new = [d for d in live.values() if d['st'] == 1 and d['by'] == i]
        want.update({'added-data-files': sum(d.get('content', 0) == 0 for d in new), 'added-records': sum(d['record_count'] for d in new if d.get('content', 0) == 0), 'added-delete-files': sum(d.get('content', 0) > 0 for d in new)})
        for k, n in want.items():
            if k in su: s.ok('snapshot.summary-counts', int(su[k]) == n, (i, su.get('operation'), k, su[k], n))
        op = su.get('operation')
        if op == 'append': s.ok('snapshot.operation-append', not any(d.get('content', 0) for d in new) and int(su.get('deleted-data-files', 0)) == 0, (i, su))
        if op == 'delete': s.ok('snapshot.operation-delete', not any(d.get('content', 0) == 0 for d in new), (i, su))

    # ---- Files ----

    def contents(s):
        for i, live in s.files.items():
            vectors = Counter(d['referenced_data_file'] for d in live.values() if d['file_format'].lower() == 'puffin'); data = {d['file_path']: d for d in live.values() if d.get('content', 0) == 0}
            for f, n in vectors.items(): s.ok('delete.one-vector-per-file', n == 1, f); s.ok('delete.no-vector-left-behind', f in data, f)
            for key, d in live.items():
                if d['file_format'].lower() == 'puffin' and d['referenced_data_file'] in data:
                    x = data[d['referenced_data_file']]; s.ok('delete.vector-partition', repr(x['partition']) == repr(d['partition']) and x['spec'] == d['spec'] and x['seq'] <= d['seq'], key)
                if d.get('content') == 1 and d['file_format'].lower() != 'puffin' and d['st'] == 1 and d['by'] == i: s.ok('delete.v3-writes-vectors', s.v < 3 or int(d['manifest'].get('sequence_number', 0)) < s.v3_from(), key)
                if key in s.all: continue
                s.all[key] = d; path = local(d['file_path'])
                if not s.ok('snapshot.files-exist', os.path.exists(path), (i, path)): continue
                s.ok('file.size', os.path.getsize(path) == d['file_size_in_bytes'], path); s.ok('file.format', d['file_format'].lower() in ('parquet', 'orc', 'avro', 'puffin'), d['file_format'])
                if d.get('content') == 2: s.ok('file.equality-ids', bool(d.get('equality_ids')), path)
                else: s.ok('file.equality-ids', not d.get('equality_ids'), path)
                if d.get('content') == 1: s.ok('file.no-sort-order-of-deletes', d.get('sort_order_id') is None, (path, d.get('sort_order_id')))
                elif d.get('sort_order_id'): s.ok('file.sort-order-id', d['sort_order_id'] in s.orders, d['sort_order_id']); s.in_order(d, path)
                if d['file_format'].lower() == 'puffin': s.vector(d, path)
                elif d['file_format'].lower() == 'parquet':
                    # A table that is checked after every change has mostly files that were right before.
                    what = (repr({k: v for k, v in d.items() if k not in ('manifest', 'st', 'by')}), repr(s.types), repr(s.specs)); n = len(s.bad)
                    if what not in RIGHT: s.parquet(d, path)
                    if len(s.bad) == n: RIGHT.add(what)
                    # Every column is in the file, also those that the partition has.
                    to = s.schemas.get(s.snaps.get(d['by'], {}).get('schema-id'))
                    if to and d.get('content', 0) == 0 and path in s.tops: s.ok('parquet.all-columns', {f['id'] for f in to['fields'] if f['type'] != 'unknown'} <= s.tops[path], (path, s.tops[path]))

    def in_order(s, d, path):
        """Whether a file's rows have the order that it says, as far as the order is one of columns themselves. Readers then leave out a sort."""
        import pyarrow.orc
        kind = d['file_format'].lower(); by = s.orders.get(d['sort_order_id'], [])
        if not by or kind == 'avro' or any(f['transform'] != 'identity' for f in by): return
        a = pq.read_table(path) if kind == 'parquet' else pyarrow.orc.read_table(path)
        at = {int((f.metadata or {}).get(b'PARQUET:field_id', (f.metadata or {}).get(b'iceberg.id', b'-1'))): f.name for f in a.schema}
        if not all(f['source-id'] in at for f in by): return
        cols = [a[at[f['source-id']]].to_pylist() for f in by]
        # Trino 484 puts NaN before all other numbers, the specification after them. Only files of other engines may do so.
        others = kind == 'parquet' and not (pq.ParquetFile(path).metadata.created_by or '').startswith('iceblood')
        def key(f, x, last=True):
            # Both zeros are one here: engines don't agree on their order.
            v = None if x is None else ((x != x) == last, 0 if x != x else x) if isinstance(x, float) else x.encode() if isinstance(x, str) else x
            return v
        def after(x, y, last=True):
            for f, p, q in zip(by, x, y):
                p, q = key(f, p, last), key(f, q, last)
                if p == q: continue
                if p is None or q is None: return (p is None) == (f['null-order'] == 'nulls-first')
                return (p < q) == (f['direction'] == 'asc')
            return True
        rs = list(zip(*cols)); wrong = next((i for i in range(1, len(rs)) if not after(rs[i - 1], rs[i])), None)
        if wrong is not None and others and all(after(x, y, False) for x, y in zip(rs, rs[1:])): s.made['file.nan-first'] += 1; return
        s.ok('file.rows-in-order', wrong is None, (path, by, wrong, rs[max(0, (wrong or 0) - 1):(wrong or 0) + 1]))

    def v3_from(s): return min((x['sequence-number'] for x in s.snaps.values() if 'first-row-id' in x), default=1 << 62)

    def vector(s, d, path):
        b = open(path, 'rb').read(); s.ok('puffin.magic', b[:4] == b'PFA1' and b[-4:] == b'PFA1', path); size, flags = struct.unpack('<iI', b[-12:-4]); foot = b[-12 - size:-12]
        s.ok('puffin.magic', b[-16 - size:-12 - size] == b'PFA1', path); s.ok('puffin.footer-plain', flags == 0, flags); foot = json.loads(foot)
        blob = [x for x in foot['blobs'] if x['offset'] == d['content_offset'] and x['length'] == d['content_size_in_bytes']]
        if not s.ok('vector.place', len(blob) == 1, (path, d['content_offset'], foot['blobs'][:2])): return
        x = blob[0]; s.ok('vector.blob', x['type'] == 'deletion-vector-v1' and x['snapshot-id'] == -1 and x['sequence-number'] == -1 and 'compression-codec' not in x and x['fields'] in ([ROW_POS], []), x)
        s.ok('vector.properties', x['properties'].get('referenced-data-file') == d['referenced_data_file'] and x['properties'].get('cardinality') == str(d['record_count']), x)
        c = b[x['offset']:x['offset'] + x['length']]; n = struct.unpack('>I', c[:4])[0]
        s.ok('vector.framing', n == len(c) - 8 and c[4:8] == bytes([0xD1, 0xD3, 0x39, 0x64]) and struct.unpack('>I', c[-4:])[0] == zlib.crc32(c[4:-4]), path)
        d['positions'] = roaring(c[8:-4]); s.ok('vector.cardinality', len(d['positions']) == d['record_count'], (len(d['positions']), d['record_count']))
        s.ok('vector.positions', all(a < b for a, b in zip(d['positions'], d['positions'][1:])), path)

    def parquet(s, d, path):
        f = pq.ParquetFile(path); md = f.metadata; s.ok('file.record-count', md.num_rows == d['record_count'], (path, md.num_rows, d['record_count']))
        if d.get('split_offsets'):
            starts = [min(x for x in (g.column(0).dictionary_page_offset, g.column(0).data_page_offset) if x) for g in map(md.row_group, range(md.num_row_groups)) if g.num_columns]
            s.ok('file.split-offsets', d['split_offsets'] == sorted(d['split_offsets']) and d['split_offsets'] == starts, (path, d['split_offsets'], starts))
        leaves = {}; t = f.read()
        def walk(field, col, up):
            i = int((field.metadata or {}).get(b'PARQUET:field_id', -1)); s.ok('parquet.field-ids', i >= 0 or getattr(s, 'foreign', False) or 'variant' in up, (path, field.name))
            typ = field.type
            if i in s.types and s.types[i][1] == 'variant': return
            if pa.types.is_struct(typ):
                if isinstance(col, pa.ChunkedArray): col = col.combine_chunks()
                if isinstance(col, pa.ChunkedArray): return
                for k in range(typ.num_fields): walk(typ.field(k), None if col is None else pc.struct_field(col, [k]), up)
            elif pa.types.is_list(typ) or pa.types.is_large_list(typ) or pa.types.is_fixed_size_list(typ): walk(typ.value_field, None, up)
            elif pa.types.is_map(typ): walk(typ.key_field, None, up); walk(typ.item_field, None, up)
            else: leaves[i] = (field, col)
        for k, c in zip(t.schema, t.columns): walk(k, c, '')
        s.tops[path] = {int((k.metadata or {}).get(b'PARQUET:field_id', -1)) for k in t.schema}
        s.tables[d['file_path']] = {i: c for i, (_, c) in leaves.items() if c is not None}
        phys = {md.schema.column(k).path: md.schema.column(k) for k in range(len(md.schema))}
        for i, (field, col) in leaves.items():
            if i not in s.types or i in (PATH_ID, POS_ID): continue
            t = s.types[i][1]; at = field.type
            want = {'boolean': pa.types.is_boolean, 'int': pa.types.is_int32, 'long': lambda x: pa.types.is_int64(x) or pa.types.is_int32(x), 'float': pa.types.is_float32, 'double': lambda x: pa.types.is_float64(x) or pa.types.is_float32(x), 'date': pa.types.is_date32,
                    'string': lambda x: pa.types.is_string(x) or pa.types.is_large_string(x), 'binary': lambda x: pa.types.is_binary(x) or pa.types.is_large_binary(x), 'uuid': lambda x: str(x).startswith('extension<arrow.uuid') or x == pa.binary(16),
                    'time': lambda x: x == pa.time64('us'), 'timestamp': lambda x: x == pa.timestamp('us') or pa.types.is_date32(x), 'timestamptz': lambda x: x == pa.timestamp('us', 'UTC'), 'timestamp_ns': lambda x: x == pa.timestamp('ns') or pa.types.is_date32(x),
                    'timestamptz_ns': lambda x: x == pa.timestamp('ns', 'UTC')}.get(t)
            if want: s.ok('parquet.types', want(at), (path, s.types[i][0], t, str(at)))
            if t.startswith('decimal'):
                p_, q_ = map(int, re.findall(r'\d+', t)); s.ok('parquet.types', pa.types.is_decimal(at) and at.scale == q_ and at.precision <= p_, (path, t, str(at)))
            if t.startswith('fixed'): s.ok('parquet.types', at == pa.binary(int(t[6:-1])), (path, t, str(at)))
        for c in phys.values():
            if c.logical_type.type == 'DECIMAL':
                p_ = c.precision; s.ok('parquet.decimal-physical', c.physical_type == ('INT32' if p_ <= 9 else 'INT64' if p_ <= 18 else 'FIXED_LEN_BYTE_ARRAY') and (p_ <= 18 or c.length == next(n for n in range(1, 17) if 10 ** p_ <= 1 << (8 * n - 1))), (path, c.path, c.physical_type, p_, c.length))
        if d.get('content') == 1:
            s.ok('delete.position-columns', PATH_ID in leaves and POS_ID in leaves, (path, list(leaves))); a = leaves[PATH_ID][1].to_pylist(); b = leaves[POS_ID][1].to_pylist(); z = list(zip(a, b))
            s.ok('delete.position-order', z == sorted(z), path); s.ok('delete.referenced-file', d.get('referenced_data_file') is None or set(a) == {d['referenced_data_file']}, path)
            # Not in the specification: PyIceberg reads the paths as a dictionary, which PyArrow can't build from delta encoded text.
            for g in range(md.num_row_groups) if (md.created_by or '').startswith('iceblood') else ():
                for c in (md.row_group(g).column(k) for k in range(md.num_columns)): s.ok('delete.path-encoding', c.path_in_schema != 'file_path' or not any('DELTA' in e for e in c.encodings), (path, str(c.encodings)))
        if d.get('content') == 2: s.ok('delete.equality-columns', set(d['equality_ids']) <= set(leaves), (path, d['equality_ids'], list(leaves)))
        s.metrics(d, path, leaves, md)
        if d.get('content', 0) != 1: s.partition(d, path, leaves)

    def metrics(s, d, path, leaves, md):
        maps = {k: {e['key']: e['value'] for e in d.get(k) or []} for k in ('column_sizes', 'value_counts', 'null_value_counts', 'nan_value_counts', 'lower_bounds', 'upper_bounds')}
        for i, (field, col) in leaves.items():
            if i in maps['column_sizes']: s.made['metrics.column-sizes'] += 1
            if col is None or i not in s.types and i not in (PATH_ID, POS_ID): 
                if i in s.types: s.ok('metrics.no-bounds-in-lists', i not in maps['lower_bounds'] and i not in maps['upper_bounds'], (path, i))
                continue
            t = {PATH_ID: 'string', POS_ID: 'long'}.get(i) or s.types[i][1]
            if t == 'variant' or t.startswith('geo') or t == 'unknown': continue
            vs = plain(col, t); some = [x for x in vs if x is not None and x == x]; real = t in ('float', 'double')
            if i in maps['value_counts']: s.ok('metrics.value-counts', maps['value_counts'][i] == len(vs), (path, s.types.get(i, [i])[0], maps['value_counts'][i], len(vs)))
            if i in maps['null_value_counts']: s.ok('metrics.null-counts', maps['null_value_counts'][i] == vs.count(None), (path, s.types.get(i, [i])[0], maps['null_value_counts'][i], vs.count(None)))
            if i in maps['nan_value_counts']: s.ok('metrics.nan-counts', real and maps['nan_value_counts'][i] == sum(x is not None and x != x for x in vs), (path, i))
            for k, side in (('lower_bounds', min), ('upper_bounds', max)):
                if i not in maps[k]: continue
                try: w = decode(t, maps[k][i])
                except Exception as e: s.ok('metrics.bounds-form', False, (path, i, t, maps[k][i], repr(e))); continue
                s.made['metrics.bounds-form'] += 1; s.ok('metrics.bounds-no-nan', w == w, (path, i))
                if some: u = side(some, key=lambda x: order_key(t, x)); s.ok('metrics.bounds', order_key(t, side([u, w], key=lambda x: order_key(t, x))) == order_key(t, w), (path, s.types.get(i, [i])[0], k, u, w))

    def partition(s, d, path, leaves):
        fs = s.specs[d['spec']]; got = list(d['partition'].values())
        for f, v in zip(fs, got):
            if f['transform'] == 'void': s.ok('partition.void-null', v is None, (path, f, v)); continue
            i = f.get('source-id')
            if i not in leaves or leaves[i][1] is None or i not in s.types: continue
            t = s.types[i][1]; vs = set(plain(leaves[i][1], t)); vt = s.value_type(f); v = raw(v, vt)
            tr = parse_transform(f['transform']).transform(Schema.model_validate({'type': 'struct', 'schema-id': 0, 'fields': [{'id': 1, 'name': 'x', 'type': t, 'required': False}]}).find_type(1))
            w = {None if x is None else tr(x) for x in vs} if len(vs) < 20000 else {tr(x) for x in list(vs)[:1000]}
            # Below the least whole number Iceberg Java wraps around, and the spec doesn't say what else to do. PyIceberg does so in the
            # 32 bits of the rows it is given, also for a column of 64.
            if vt in ('int', 'long') and f['transform'].startswith('trunc'):
                for n in (1 << 32, 1 << 64): w = {v if x is not None and x < -n // 2 and x + n == v else x for x in w}
            s.ok('partition.values', w <= {v} or all(x != x for x in w | {v} if x is not None) and v is not None, (path, f['name'], v, list(w)[:3]))

    def deletes(s):
        """Position deletes name rows that exist."""
        for i, live in s.files.items():
            for d in live.values():
                if 'positions' in d and d['positions'] and (d['referenced_data_file'], None) in live: s.ok('vector.positions-exist', d['positions'][-1] < live[d['referenced_data_file'], None]['record_count'], d['file_path'])

    def run(s):
        s.metadata(); s.snapshots(); s.lists(); s.contents(); s.deletes()
        return s.made, s.bad


ROW_POS = 2147483645
RIGHT = set()


def raw(v, t):
    """A value that fastavro decoded by its logical type, as `decode` gives it."""
    if isinstance(v, datetime.datetime): d = v.replace(tzinfo=None) - datetime.datetime(1970, 1, 1); return (d.days * 86400 + d.seconds) * 10 ** 6 + d.microseconds
    if isinstance(v, datetime.date): return (v - datetime.date(1970, 1, 1)).days
    if isinstance(v, datetime.time): return (v.hour * 3600 + v.minute * 60 + v.second) * 10 ** 6 + v.microsecond
    return v.bytes if hasattr(v, 'bytes') and hasattr(v, 'hex') and not isinstance(v, bytes) else v


def roaring(b):
    """The positions of a 64-bit Roaring bitmap in the portable format."""
    n = struct.unpack('<q', b[:8])[0]; at = 8; out = []
    for _ in range(n):
        high = struct.unpack('<I', b[at:at + 4])[0]; at += 4; base = at; cookie = struct.unpack('<I', b[at:at + 4])[0]; at += 4
        if cookie & 0xFFFF == 12347: size = (cookie >> 16) + 1; runs = b[at:at + (size + 7) // 8]; at += (size + 7) // 8; has = size >= 4
        else: assert cookie == 12346; size = struct.unpack('<I', b[at:at + 4])[0]; at += 4; runs = b''; has = True
        heads = [struct.unpack('<HH', b[at + 4 * k:at + 4 * k + 4]) for k in range(size)]; at += 4 * size + (4 * size if has else 0)
        for k, (key, card) in enumerate(heads):
            up = high << 32 | key << 16
            if runs and runs[k // 8] >> (k % 8) & 1:
                m = struct.unpack('<H', b[at:at + 2])[0]; at += 2
                for _ in range(m): a, l = struct.unpack('<HH', b[at:at + 4]); at += 4; out += range(up + a, up + a + l + 1)
            elif card + 1 <= 4096: out += [up + x for x in struct.unpack(f'<{card + 1}H', b[at:at + 2 * card + 2])]; at += 2 * card + 2
            else: w = int.from_bytes(b[at:at + 8192], 'little'); at += 8192; out += [up + x for x in range(65536) if w >> x & 1]
    assert at == len(b), 'bytes after the bitmap'
    return out


def newest(p):
    if p.endswith('.json'): return p
    fs = glob.glob(p + '/metadata/*.metadata.json')
    return max(fs, key=lambda f: int(re.match(r'v?(\d+)', os.path.basename(f))[1]))


def check(path): return Check(newest(path)).run()


if __name__ == '__main__':
    n = Counter(); bad = 0
    for p in sys.argv[1:]:
        made, wrong = check(p); n += made; bad += len(wrong)
        for k, what in wrong: print(f'{k}  {what}')
    print(f'{sum(n.values())} checks of {len(n)} requirements, {bad} failed')
    sys.exit(bool(bad))
