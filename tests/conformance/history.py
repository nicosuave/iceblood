"""Checks what each commit changed in an Iceberg table: the metadata file before it against the one after, as far back as `metadata-log` goes and files are there.

    python3 history.py path/to/x.metadata.json ..

A single metadata file can be right while the step to it broke a promise: an id used again, a type changed to one that old files can't be read as, a snapshot that is another one now.
Checks have names as in `spec.py`, and `check(metadata_file)` returns the same.
"""
import os, re, sys
from collections import Counter
from spec import fields_of, local, metadata, newest

WIDER = {('int', 'long'), ('float', 'double'), ('date', 'timestamp'), ('date', 'timestamp_ns')}
SEEN = {}


def promotes(a, b):
    """Whether a column of type `a` may become one of type `b`."""
    if isinstance(a, dict) or isinstance(b, dict): return isinstance(a, dict) and isinstance(b, dict) and a['type'] == b['type']
    if a == b or a == 'unknown' or (a, b) in WIDER: return True
    p, q = (re.fullmatch(r'decimal\((\d+),\s*(\d+)\)', x) for x in (a, b))
    return bool(p and q) and p[2] == q[2] and int(p[1]) <= int(q[1])


def step(a, b):
    """The checks of one commit: metadata `a` before and `b` after it."""
    made = Counter(); bad = []
    def ok(name, good, what=''):
        made['change.' + name] += 1
        if not good: bad.append(('change.' + name, str(what)[:400]))
    by = lambda m, k, i: {x.get(i, 0): x for x in m.get(k) or []}
    v, w = a['format-version'], b['format-version']; ok('format-version', v <= w, (v, w)); ok('uuid', a.get('table-uuid') in (None, b.get('table-uuid')), (a.get('table-uuid'), b.get('table-uuid')))
    for k in ('last-column-id', 'last-partition-id', 'last-sequence-number', 'next-row-id', 'last-updated-ms'):
        if k in a and k in b: ok('never-back', a[k] <= b[k], (k, a[k], b[k]))

    # Schemas, specs, orders and snapshots stay what they were for as long as they are there.
    was, now = by(a, 'schemas', 'schema-id'), by(b, 'schemas', 'schema-id')
    for i in was.keys() & now.keys(): ok('schemas-stay', was[i] == now[i], (i, was[i], now[i]))
    if was and now:
        ids = {}; [ids.update({k: x for k, x in fields_of(s).items()}) for s in (*was.values(), was[a['current-schema-id']])]; cur = fields_of(now[b['current-schema-id']]); had = fields_of(was[a['current-schema-id']])
        for k, (name, t, required, f) in cur.items():
            if k not in ids: ok('new-field-ids', k > a['last-column-id'], (k, name, a['last-column-id'])); ok('new-required-has-default', not required or not had or f.get('type') is None or 'initial-default' in f or '.' in name or not b.get('current-snapshot-id'), (k, name)); continue
            old = ids[k]; ok('promotion', promotes(old[1], t), (k, name, old[1], t))
            if k in had: ok('required-only-relaxed', old[2] or not required, (k, name)); ok('initial-default-stays', old[3].get('initial-default') == f.get('initial-default') or old[1] != t, (k, name, old[3].get('initial-default'), f.get('initial-default')))
    was, now = by(a, 'partition-specs', 'spec-id'), by(b, 'partition-specs', 'spec-id'); same = lambda s: [(f.get('source-id'), f['transform'], f['name']) for f in s['fields']]
    for i in was.keys() & now.keys(): ok('specs-stay', was[i] == now[i], (i, was[i], now[i]))
    for i in now.keys() - was.keys():
        ok('no-equal-spec', same(now[i]) not in [same(s) for s in was.values()], (i, now[i]))
        for f in now[i]['fields']:
            old = [g['field-id'] for s in was.values() for g in s['fields'] if (g.get('source-id'), g['transform']) == (f.get('source-id'), f['transform'])]
            if w >= 2: ok('partition-field-ids', f['field-id'] in old if old else f['field-id'] > a.get('last-partition-id', 999), (f, old, a.get('last-partition-id')))
    was, now = by(a, 'sort-orders', 'order-id'), by(b, 'sort-orders', 'order-id')
    for i in was.keys() & now.keys(): ok('orders-stay', was[i] == now[i], (i, was[i], now[i]))
    was, now = by(a, 'snapshots', 'snapshot-id'), by(b, 'snapshots', 'snapshot-id')
    for i in was.keys() & now.keys(): ok('snapshots-stay', {**was[i], 'sequence-number': was[i].get('sequence-number', 0)} == {**now[i], 'sequence-number': now[i].get('sequence-number', 0)}, (i, was[i], now[i]))

    # New snapshots.
    new = sorted((now[i] for i in now.keys() - was.keys()), key=lambda s: s.get('sequence-number', 0)); seq = a.get('last-sequence-number', 0); row = a.get('next-row-id', 0)
    for s in new:
        ok('snapshot-ids', s['snapshot-id'] > 0, s['snapshot-id'])
        if w >= 2 and v >= 2: seq += 1; ok('next-sequence-number', s['sequence-number'] == seq, (s['sequence-number'], seq))
        if w >= 3: ok('first-row-id', s.get('first-row-id') is not None and s['first-row-id'] >= row, (s.get('first-row-id'), row)); row = (s.get('first-row-id') or 0) + (s.get('added-rows') or 0)
    if new and w >= 3: ok('next-row-id', b['next-row-id'] >= row, (b['next-row-id'], row))
    if not new and w >= 3 and v >= 3: ok('next-row-id', b['next-row-id'] >= row, (b['next-row-id'], row))
    if v < 3 <= w and not new: ok('row-ids-start-at-0', b['next-row-id'] == 0, b['next-row-id'])
    cur = lambda m: None if m.get('current-snapshot-id') in (None, -1) else m['current-snapshot-id']
    log = [(x['snapshot-id'], x['timestamp-ms']) for x in b.get('snapshot-log', [])]; old = [(x['snapshot-id'], x['timestamp-ms']) for x in a.get('snapshot-log', [])]
    if cur(a) != cur(b) and cur(b): ok('snapshot-log', bool(log) and log[-1][0] == cur(b), log[-2:])
    # Entries go only with a snapshot that expired, and then all before it do.
    if cur(b) and not log[:len(old)] == old: gone = [i for i, (n, _) in enumerate(old) if n not in now]; ok('snapshot-log-kept', bool(gone) and log[:len(old) - max(gone) - 1] == old[max(gone) + 1:], (old, log))
    return made, bad


def check(path):
    made = Counter(); bad = []; path = newest(path); m = metadata(path); files = [local(x['metadata-file']) for x in m.get('metadata-log', [])] + [path]
    for p, q in zip(files, files[1:]):
        if (p, q) not in SEEN:
            if not (os.path.exists(p) and os.path.exists(q)): continue
            SEEN[p, q] = 0; n, wrong = step(metadata(p), metadata(q)); made += n; bad += [(k, f'{x} by {os.path.basename(q)}') for k, x in wrong]
    return made, bad


if __name__ == '__main__':
    n = Counter(); bad = 0
    for p in sys.argv[1:]:
        made, wrong = check(p); n += made; bad += len(wrong)
        for k, what in wrong: print(f'{k}  {what}')
    print(f'{sum(n.values())} checks of {len(n)} requirements, {bad} failed'); sys.exit(bool(bad))
