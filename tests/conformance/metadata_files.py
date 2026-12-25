#!/usr/bin/env python3
"""The table metadata that Iceberg's Java, Rust and Go projects test their own readers with: what they read is read with the same columns, and what
they refuse is refused. Damaged variants of valid files follow.

    python3 tests/conformance/metadata_files.py ./iceblood"""
import glob, gzip, json, os, shutil, sys, tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from corpora import fetch, ask, Crash

BINARY = os.path.abspath(sys.argv[1])
W = tempfile.mkdtemp()
# Refused by the projects' own tests. Rust's `UnsupportedVersion` lacks what version 3 requires.
REFUSED = ('Missing', 'NotFound', 'NoValidSchema', 'Unsupported')
# Refused by Java alone, for a schema without `"type": "struct"`; Rust, Go and PyIceberg read it.
LENIENT = {'TableMetadataV1MissingSchemaType.json'}
# Read by the others, which have the keys.
UNSUPPORTED = {'TableMetadataV3ValidEncryption.json': 'encrypted'}


def columns(name, text):
    """What iceblood says the columns of a table with this metadata are, or None and why not. No snapshot is read."""
    d = f'{W}/{name}/t/metadata'; os.makedirs(d)
    open(d + '/v1.metadata.json', 'wb').write(text); open(d + '/version-hint.text', 'w').write('1')
    names, rows = ask(BINARY, 'describe t', '--folder', f'{W}/{name}')
    return ([r[0] for r in rows], None) if names is not None else (None, rows)


def expected(m):
    ss = m.get('schemas') or [m['schema']]; now = m.get('current-schema-id', ss[-1].get('schema-id', 0))
    return [f['name'] for f in next(s for s in ss if s.get('schema-id', now) == now)['fields']]


def of_projects():
    for repo, where in (('apache/iceberg', 'core/src/test/resources'), ('apache/iceberg-rust', 'crates/iceberg/testdata'), ('apache/iceberg-go', 'table/testdata')):
        d = fetch(repo)
        for p in sorted(glob.glob(f'{d}/{where}/**/*able*etadata*.json', recursive=True)):
            n = os.path.basename(p); raw = open(p, 'rb').read()
            if 'zstd' in n: continue
            yield f"{repo.split('/')[1]} {n}", raw, not any(x in n for x in REFUSED) or n in LENIENT, n


def damaged():
    """The valid files of versions 1 to 3 without one member each, or with one that says nonsense."""
    d = fetch('apache/iceberg') + '/core/src/test/resources/TableMetadata'
    optional = {'table-uuid', 'properties', 'snapshots', 'snapshot-log', 'metadata-log', 'current-snapshot-id', 'refs', 'statistics', 'partition-statistics', 'encryption-keys',
                # Java needs it, but the first writers of version 3 didn't have it, and rows don't depend on it.
                'next-row-id'}
    for v, f in ((1, 'V1Valid'), (2, 'V2ValidMinimal'), (3, 'V3ValidMinimal')):
        m = json.load(open(f'{d}{f}.json'))
        for k in m:
            if v == 1 and k == 'format-version' : continue
            # Version 1 has these under names of its own, or takes the only schema and spec there are.
            ok = k in optional or v == 1 and k in ('current-schema-id', 'default-spec-id', 'last-partition-id', 'sort-orders', 'default-sort-order-id', 'last-sequence-number')
            yield f'v{v} without {k}', json.dumps({a: b for a, b in m.items() if a != k}).encode(), ok, ''
    m = json.load(open(f'{d}V2ValidMinimal.json'))
    for k, x in (('current-schema-id', 99), ('default-spec-id', 99), ('current-snapshot-id', 99), ('format-version', 0), ('format-version', 4), ('format-version', '2'), ('schemas', []), ('schemas', {}), ('partition-specs', 3), ('location', 5)):
        yield f'{k} is {x!r}', json.dumps({**m, k: x}).encode(), False, ''
    whole = json.dumps(m).encode()
    yield 'gzip', gzip.compress(whole), True, ''
    for n in (0, 1, len(whole) // 2, len(whole) - 1): yield f'first {n} bytes', whole[:n], False, ''


def one(i, case):
    name, text, good, file = case
    try: got, why = columns(str(i), text)
    except Crash as e: return 'WRONG', name, str(e)
    if file in UNSUPPORTED: return ('unsupported', name, '') if got is None and UNSUPPORTED[file] in why else ('WRONG', name, f'{got} {why}')
    if not good: return ('refused', name, '') if got is None else ('WRONG', name, 'read, but should be refused')
    if got is None: return 'WRONG', name, why
    try: want = expected(json.loads(text if text[:2] != b'\x1f\x8b' else gzip.decompress(text)))
    except Exception as e: return 'WRONG', name, repr(e)
    return ('read', name, '') if [c for c in got if '.' not in c] == want else ('WRONG', name, f'columns {got} instead of {want}')


cases = [c for c in (*of_projects(), *damaged())]
with ThreadPoolExecutor(4) as pool: said = list(pool.map(one, range(len(cases)), cases))
for k, n, why in said:
    if k == 'WRONG': print(k, n, why)
total = Counter(k for k, _, _ in said)
print(', '.join(f'{n} {k}' for k, n in total.items()))
shutil.rmtree(W)
sys.exit(total['WRONG'] > 0)
