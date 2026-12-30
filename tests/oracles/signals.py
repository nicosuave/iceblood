"""Observed execution features from the pipe's --profile-output JSON lines."""
import json


# pkg/engine/profile.blood gives common steps a short span name. Other names
# can include paths, column names, expressions and row counts. Never keep those.
KINDS = {'scan', 'filter', 'compute', 'unnest', 'join', 'aggregate', 'top', 'collect'}
STAGES = {
    'one row': 'one',
    "the build side's rows without a match": 'unmatched',
    'build join indexes': 'build',
    'prepare branches': 'branches',
    'merge': 'merge',
    'sort rows for windows': 'window_sort',
    'compute window calls': 'window',
    'load spilled rows': 'reload',
    'spill a table': 'spill',
    'count values in bitmaps': 'bitmap_count',
    'count values': 'count',
    'add shared groups': 'shared_groups',
}
COUNTERS = ('files_skipped', 'row_groups_skipped', 'pages_skipped', 'delete_bitmap_bytes')


def kind(span):
    text = span['attributes']['iceblood.step']
    if not isinstance(text, str): raise ValueError('invalid step label')
    if text.startswith('read a table of '): return 'read'
    if text in STAGES: return STAGES[text]
    name = span['name']
    return name if name in KINDS else 'other'


def features(root):
    """Edges join adjacent steps within a pipeline, never across source branches."""
    found = set()
    def visit(span):
        attrs = span['attributes']
        if not isinstance(attrs, dict): raise ValueError('invalid span attributes')
        for key in COUNTERS:
            if attrs.get('iceblood.' + key, 0) > 0: found.add(key)
        if attrs.get('iceblood.spill_written_bytes', 0) > 0 or attrs.get('iceblood.spill_read_bytes', 0) > 0:
            found.add('spill')
        previous = None
        for child in span['spans']:
            if 'iceblood.step' in child['attributes']:
                step = kind(child)
                found.add('step:' + step)
                if previous and step not in ('scan', 'read', 'one', 'unmatched'):
                    found.add(f'edge:{previous}>{step}')
                previous = step
            visit(child)
    visit(root)
    return frozenset(found)


def read_signals(path, offset, rows):
    """Exactly one complete profile must follow the offset taken before the query."""
    with path.open('rb') as f:
        f.seek(offset)
        line = f.read()
    if not line: raise ValueError('no new profile for this statement')
    if not line.endswith(b'\n'): raise ValueError('truncated profile')
    record = json.loads(line)
    if record['incomplete'] or record['spans_dropped']: raise ValueError('incomplete trace')
    root, = record['spans']
    if 'error' in root or root['attributes']['db.response.returned_rows'] != rows:
        raise ValueError(f'profile does not match the result of {rows} rows')
    return features(root)
