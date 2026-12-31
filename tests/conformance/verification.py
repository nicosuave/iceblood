"""The reference tables of apache/iceberg-verification, read at every snapshot, against the rows that its expected/scan.json
derives from the specification.

Each table is opened from its metadata file with iceberg_scan, at each snapshot that expected/scan.json lists, and its rows are
written to Parquet by iceblood and read back with pyarrow, so that every value keeps its type. Values are then put in the corpus'
encoding (field IDs as keys, longs and decimals as text, binary as upper-case hex, maps as keys and values) by the Iceberg type
of the snapshot's schema, and compared with the expected rows as a multiset.

Tables whose paths start at the corpus' sentinel root resolve through /tmp/iceberg-verification, a symlink to the checkout.

    python3 tests/conformance/verification.py ./iceblood
"""
import datetime, json, os, re, sys, tempfile, uuid
from collections import Counter
from decimal import Decimal

import pyarrow.parquet as pq

import corpora

SENTINEL = '/tmp/iceberg-verification'

# Row lineage, by its reserved field IDs, read where the expected rows have it.
LINEAGE = [{'id': 2147483540, 'name': '_row_id', 'type': 'long'}, {'id': 2147483539, 'name': '_last_updated_sequence_number', 'type': 'long'}]

# Fields iceblood can't give yet, by table, with why. Rows are compared without them, and they are counted apart.
UNREAD = {
    'v3/row-lineage-parquet-data': ({2147483540, 2147483539}, "iceberg_scan exposes no virtual columns: _row_id, _last_updated_sequence_number"),
}
# Tables not compared at all yet, with why.
SKIPPED = {
    'v3/variant-parquet-data': "the corpus' tagged variant encoding isn't mapped from Parquet's yet",
}


def link(root):
    """Points the sentinel root at the checkout, as the corpus' README says."""
    if os.path.islink(SENTINEL):
        if os.path.realpath(SENTINEL) == os.path.realpath(root): return
        os.remove(SENTINEL)
    elif os.path.exists(SENTINEL):
        sys.exit(f'{SENTINEL} exists and isn\'t a symlink: move it away')
    os.symlink(root, SENTINEL)


def quoted(name): return '"' + name.replace('"', '""') + '"'


def encode(t, v):
    """`v`, as pyarrow reads it, in the corpus' encoding for Iceberg type `t`."""
    if v is None: return None
    if isinstance(t, dict):
        kind = t['type']
        if kind == 'struct':
            return {str(f['id']): encode(f['type'], v.get(f['name'])) for f in t['fields']}
        if kind == 'list':
            return [encode(t['element'], x) for x in v]
        if kind == 'map':
            pairs = list(v.items()) if isinstance(v, dict) else list(v)
            return {'keys': [encode(t['key'], k) for k, _ in pairs], 'values': [encode(t['value'], x) for _, x in pairs]}
        raise ValueError(f'type {kind}')
    if t in ('long',): return str(v)
    if t in ('int', 'boolean', 'float', 'double'): return v
    if t.startswith('decimal'):
        scale = int(re.match(r'decimal\(\s*\d+\s*,\s*(\d+)\s*\)', t).group(1))
        return f'{Decimal(v):.{scale}f}'
    if t == 'date': return v.isoformat()
    if t == 'time': return v.strftime('%H:%M:%S.%f')
    if t in ('timestamp', 'timestamp_ns'): return v.strftime('%Y-%m-%dT%H:%M:%S.%f')
    if t in ('timestamptz', 'timestamptz_ns'):
        return v.astimezone(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f') + '+00:00'
    if t == 'string': return v
    if t == 'uuid': return str(uuid.UUID(bytes=bytes(v))) if isinstance(v, (bytes, bytearray)) else str(uuid.UUID(str(v)))
    if t == 'binary' or t.startswith('fixed'): return bytes(v).hex().upper()
    raise ValueError(f'type {t}')


def canon(row): return json.dumps(row, sort_keys=True)


def check(binary, root, entry, out):
    """Results of one table: a (snapshot, verdict, detail) for each snapshot."""
    name = entry['name']
    metadata = os.path.join(SENTINEL, 'reference-tables', entry['metadata'])
    expected = json.load(open(os.path.join(root, 'reference-tables', name, 'expected', 'scan.json')))['snapshots']
    meta = json.load(open(os.path.join(root, 'reference-tables', entry['metadata'])))
    schemas = {s['schema-id']: s for s in meta['schemas']}
    snapshot_schema = {str(s['snapshot-id']): s.get('schema-id', meta.get('current-schema-id', 0)) for s in meta.get('snapshots', [])}
    unread, _ = UNREAD.get(name, (set(), ''))
    results = []
    for snap in expected:
        sid = snap['snapshot-id']
        named = {k for r in snap['rows'] for k in r}
        fields = [f for f in schemas[snapshot_schema[sid]]['fields'] + LINEAGE if str(f['id']) in named and f['id'] not in unread]
        file = os.path.join(out, f'{abs(hash((name, sid)))}.parquet')
        cols = ', '.join(quoted(f['name']) for f in fields)
        sql = f"COPY (SELECT {cols} FROM iceberg_scan('{metadata}', snapshot_from_id => {sid})) TO '{file}' (FORMAT parquet)"
        try:
            names, said = corpora.ask(binary, sql)
        except corpora.Crash as e:
            results.append((sid, 'CRASH', str(e))); continue
        if names is None:
            results.append((sid, 'ERROR', said)); continue
        got = Counter()
        for r in pq.read_table(file).to_pylist():
            got[canon({str(f['id']): encode(f['type'], r[f['name']]) for f in fields})] += 1
        keep = {str(f['id']) for f in fields}
        want = Counter(canon({k: v for k, v in r.items() if k in keep}) for r in snap['rows'])
        if got == want:
            results.append((sid, 'ok', ''))
        else:
            missing, extra = want - got, got - want
            results.append((sid, 'WRONG', f'{sum(missing.values())} rows missing, e.g. {next(iter(missing), "")}; {sum(extra.values())} more, e.g. {next(iter(extra), "")}'))
    return results


if __name__ == '__main__':
    binary = os.path.abspath(sys.argv[1])
    root = corpora.fetch('apache/iceberg-verification')
    link(root)
    tables = json.load(open(os.path.join(root, 'reference-tables', 'index.json')))['tables']
    n = Counter()
    with tempfile.TemporaryDirectory() as out:
        for entry in tables:
            if entry['name'] in SKIPPED:
                n['skipped'] += 1; print(f"skipped  {entry['name']}: {SKIPPED[entry['name']]}"); continue
            for sid, verdict, detail in check(binary, root, entry, out):
                n[verdict] += 1
                if verdict != 'ok' or '-v' in sys.argv: print(f"{verdict:8} {entry['name']} @ {sid}  {detail[:400]}")
            if entry['name'] in UNREAD: print(f"unread   {entry['name']}: {UNREAD[entry['name']][1]}")
    print(', '.join(f'{v} {k}' for k, v in sorted(n.items())))
    sys.exit(any(k.isupper() for k in n))
