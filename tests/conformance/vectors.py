#!/usr/bin/env python3
"""Deletion vectors that Iceberg's Java and Go projects test their own readers with, each put in the place of the one of a table by iceblood.
The positions are those of a second decoder (`roaring` in spec.py), and whole and damaged vectors are told apart.

    python3 tests/conformance/vectors.py ./iceblood        (needs fastavro)"""
import glob, json, os, shutil, struct, subprocess, sys, tempfile, zlib
import fastavro
from corpora import fetch, ask, Crash
import spec

BINARY = os.path.abspath(sys.argv[1]); ROWS = 200_000
W = tempfile.mkdtemp(); bad = 0; total = {}


def run(sql, where):
    names, rows = ask(BINARY, sql, '--folder', where)
    if names is None: raise ValueError(rows)
    return rows


def table_with(name, blob, count):
    """A copy of the table whose deletion vector is `blob`, said to delete `count` rows."""
    d = f'{W}/{name}'; shutil.copytree(f'{W}/base', d)
    for p in glob.glob(d + '/t/metadata/*.json'):
        text = open(p).read(); open(p, 'w').write(text.replace(f'{W}/base/', d + '/'))
    for p in glob.glob(d + '/t/metadata/*.avro'):
        with open(p, 'rb') as f: r = fastavro.reader(f); rows = list(r); schema = r.writer_schema; meta = {k: v for k, v in r.metadata.items() if not k.startswith('avro.')}
        for x in rows:
            if 'manifest_path' in x: x['manifest_path'] = x['manifest_path'].replace(f'{W}/base/', d + '/'); continue
            f = x['data_file']; f['file_path'] = f['file_path'].replace(f'{W}/base/', d + '/')
            if f.get('referenced_data_file'): f['referenced_data_file'] = f['referenced_data_file'].replace(f'{W}/base/', d + '/')
            if f['content'] != 1: continue
            foot = json.dumps({'blobs': [{'type': 'deletion-vector-v1', 'fields': [2147483645], 'snapshot-id': -1, 'sequence-number': -1, 'offset': 4, 'length': len(blob), 'properties': {'referenced-data-file': f['referenced_data_file'], 'cardinality': str(count)}}], 'properties': {}}).encode()
            whole = b'PFA1' + blob + b'PFA1' + foot + struct.pack('<i', len(foot)) + b'\0\0\0\0PFA1'
            open(f['file_path'], 'wb').write(whole)
            f['content_offset'] = 4; f['content_size_in_bytes'] = len(blob); f['record_count'] = count; f['file_size_in_bytes'] = len(whole)
        with open(p, 'wb') as f: fastavro.writer(f, schema, rows, metadata=meta)
    for p in glob.glob(d + '/t/metadata/snap-*.avro'):
        with open(p, 'rb') as f: r = fastavro.reader(f); rows = list(r); schema = r.writer_schema; meta = {k: v for k, v in r.metadata.items() if not k.startswith('avro.')}
        for x in rows: x['manifest_length'] = os.path.getsize(x['manifest_path'])
        with open(p, 'wb') as f: fastavro.writer(f, schema, rows, metadata=meta)
    return d


def say(kind, name, why=''):
    global bad
    total[kind] = total.get(kind, 0) + 1
    if kind == 'WRONG': bad = 1; print(kind, name, why)


def framed(bitmap):
    body = b'\xd1\xd3\x39\x64' + bitmap
    return struct.pack('>I', len(body)) + body + struct.pack('>I', zlib.crc32(body))


run('create table t (i int) with (\'format-version\' = 3)', W + '/base'); run(f'insert into t select i from range({ROWS}) r(i)', W + '/base'); run('delete from t where i = 7', W + '/base')
cases = []
for repo, where in (('apache/iceberg', 'core/src/test/resources/org/apache/iceberg/deletes'), ('apache/iceberg-go', 'table/dv/testdata/deletes')):
    for p in sorted(glob.glob(f'{fetch(repo)}/{where}/*.bin')):
        b = open(p, 'rb').read()
        # The bare bitmaps are those of Roaring's own 64-bit format, without length, magic and checksum around them.
        cases.append((repo.split('/')[1] + ' ' + os.path.basename(p), b if b[4:8] == b'\xd1\xd3\x39\x64' else framed(b)))
for i, (name, blob) in enumerate(cases):
    if 'highvals' in name:
        # Positions past 2^63 - 1, which Java and Go refuse.
        try: run('select sum(i) s from t', table_with(str(i), blob, 1)); say('WRONG', name, 'read, but should be refused')
        except (ValueError, Crash) as e: say('WRONG' if isinstance(e, Crash) else 'refused', name, e)
        continue
    want = sorted(spec.roaring(blob[8:-4]))
    try:
        d = table_with(str(i), blob, len(want))
        gone = [int(r[0]) for r in run(f'select r.i from range({ROWS}) r(i) anti join t on t.i = r.i order by 1', d)]
        if gone != [p for p in want if p < ROWS]: say('WRONG', name, f'{len(gone)} rows gone, {sum(p < ROWS for p in want)} expected'); continue
        if len(want) < 1_000_000:
            at = [int(r[0]) for r in run('select pos from t.position_deletes order by 1', d)]
            if at != want: say('WRONG', name, f'position_deletes has {len(at)} positions, {len(want)} expected'); continue
        say('right', name)
    except (ValueError, Crash) as e: say('WRONG', name, e)
    if not want: continue
    # Damaged: a flipped bit in the bitmap, one in the checksum, another magic number, cut short, another count.
    n = len(blob)
    for k, (what, b, count) in enumerate((('a flipped bit', blob[:n // 2] + bytes([blob[n // 2] ^ 1]) + blob[n // 2 + 1:], len(want)), ('checksum', blob[:-1] + bytes([blob[-1] ^ 1]), len(want)),
                                          ('magic', blob[:4] + b'\0' + blob[5:], len(want)), ('cut short', blob[:n // 2], len(want)), ('length', struct.pack('>I', n) + blob[4:], len(want)), ('count', blob, len(want) + 1))):
        try:
            d = table_with(f'{i}-{k}', b, count)
            try: run('select sum(i) s from t', d); say('WRONG', name + ', ' + what, 'read, but should be refused')
            except ValueError: say('refused', name)
        except Crash as e: say('WRONG', name + ', ' + what, e)
print(', '.join(f'{n} {k}' for k, n in total.items()))
shutil.rmtree(W)
sys.exit(bad)
