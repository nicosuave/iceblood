"""Real files with a few bytes changed: an error, or the rows of the sound file, but never other rows without a word.

    python3 damaged.py BIN parquet FILE.parquet..      also csv and json
    python3 damaged.py BIN orc FILE.orc..              also avro: the file as the only one of an Iceberg table
    python3 damaged.py BIN table DIR..                 Iceberg tables, one of whose files is changed; paths as their metadata has them
    [--rounds N] [--seed N] [--keep DIR]

README.md has the outcomes and where to get such files.
"""
import argparse, collections, concurrent.futures, csv, io, json, os, random, re, shutil, subprocess, sys, tempfile
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'apps', 'fuzz'))
import seeds

def run(cmd, cwd=None, seconds=60):
    try: p = subprocess.run(cmd, capture_output=True, text=True, errors='replace', timeout=seconds, cwd=cwd)
    except subprocess.TimeoutExpired: return 'CRASH', 'no answer in time'
    if p.returncode not in (0, 1) or 'panic' in p.stderr or 'trap' in p.stderr: return 'CRASH', f'{p.returncode} {p.stderr.strip()[-300:]}'
    return ('error', p.stderr.strip()[:300]) if p.returncode else ('rows', p.stdout)

def rows(text): return sorted(tuple({'-0.0': '0.0', '-nan': 'nan', 'NULL': ''}.get(x, x) for x in r) for r in csv.reader(io.StringIO(text)))

# What another reader says, for the formats that DuckDB doesn't read by path.
OTHER = {
    'parquet': 'import pyarrow.parquet as pq; pq.read_table(f, page_checksum_verification=True, use_threads=False).validate(full=True)',
    'orc': 'import pyarrow.orc as po; po.ORCFile(f).read().validate(full=True)',
    'avro': 'import fastavro; [0 for _ in fastavro.reader(open(f, "rb"))]',
}
# iceblood passes on what --verify-files doesn't look at: decimals of more than 18 digits, and text and decimals in pages of rare encodings.
VALUES = r'utf-?8|unicode|string encoding|does not fit in precision'
def other(form, f): return run([sys.executable, '-I', '-c', f'import sys; f = sys.argv[1]\ntry: {OTHER[form]}\nexcept Exception as e: sys.exit(f"{{type(e).__name__}}: {{e}}"[:300])', f])

def damage(b, r):
    """`b` with one change, and what it was."""
    b, n = bytearray(b), len(b)
    # Many are near an end, where footers and headers are.
    def place(): return r.randrange(n) if r.random() < .5 else r.choice([n - 1 - r.randrange(min(n, 600)), r.randrange(min(n, 600))])
    at, how = place(), r.randrange(6)
    if how < 2: b[at] ^= 1 << r.randrange(8); what = 'bit'
    elif how == 2: b[at] = r.choice([0, 1, 127, 128, 255, r.randrange(256)]); what = 'byte'
    elif how == 3: k = r.choice([4, 16, 512]); b[at:at + k] = bytes(len(b[at:at + k])); what = f'{k} zeros'
    elif how == 4: k = r.choice([1, 8, 100]); del b[at:at + k]; what = f'{k} left out'
    else: k = r.choice([8, 64]); to = r.randrange(n); part = b[at:at + k]; b[to:to + len(part)] = part; what = f'{k} from {at} to {to}'
    return bytes(b), f'{what} at {at} of {n}'

def iceberg_type(t, ids):
    """Of a type of Arrow, or None if Iceberg has none."""
    import pyarrow.types as T
    plain = [(T.is_boolean, 'boolean'), (T.is_int8, 'int'), (T.is_int16, 'int'), (T.is_int32, 'int'), (T.is_int64, 'long'), (T.is_float32, 'float'), (T.is_float64, 'double'), (T.is_string, 'string'), (T.is_binary, 'binary'), (T.is_date, 'date')]
    for test, name in plain:
        if test(t): return name
    if T.is_timestamp(t): return 'timestamptz' if t.tz else 'timestamp'
    if T.is_decimal(t): return f'decimal({t.precision},{t.scale})'
    def of(x): return next(ids), iceberg_type(x, ids)
    if T.is_struct(t): return {'type': 'struct', 'fields': [dict(zip(['id', 'type'], of(f.type)), name=f.name, required=False) for f in t]}
    if T.is_map(t): (k, key), (v, value) = of(t.key_type), of(t.item_type); return {'type': 'map', 'key-id': k, 'key': key, 'value-id': v, 'value': value, 'value-required': False}
    if T.is_list(t): e, item = of(t.value_type); return {'type': 'list', 'element-id': e, 'element': item, 'element-required': False}

def names(t):
    """The name mapping of a type."""
    if not isinstance(t, dict): return []
    if t['type'] == 'struct': return [{'field-id': f['id'], 'names': [f['name']], 'fields': names(f['type'])} for f in t['fields']]
    if t['type'] == 'list': return [{'field-id': t['element-id'], 'names': ['element'], 'fields': names(t['element'])}]
    return [{'field-id': t['key-id'], 'names': ['key'], 'fields': names(t['key'])}, {'field-id': t['value-id'], 'names': ['value'], 'fields': names(t['value'])}]

def schema_of(form, f):
    """An Iceberg schema for a file, and its number of rows."""
    import itertools, fastavro, pyarrow as pa, pyarrow.orc as po
    if form == 'orc': o = po.ORCFile(f); arrow, n = o.schema, o.nrows
    else: t = pa.Table.from_pylist(list(fastavro.reader(open(f, 'rb')))); arrow, n = t.schema, len(t)
    ids = itertools.count(1)
    return iceberg_type(pa.struct(list(arrow)), ids), n

class Source:
    """A file, or a table with several, and how to ask for its rows."""
    def __init__(self, form, path):
        self.form, self.path, self.name = form, path, path.strip('/').replace('/', '_')[-60:]
        if form in ('orc', 'avro'): self.schema, self.count = schema_of(form, path)
        if not os.path.getsize(path): raise ValueError("it is empty")
        self.files = [path] if form != 'table' else sorted(os.path.join(d, f) for d, _, fs in os.walk(path) for f in fs if not f.endswith('.crc') and os.path.getsize(os.path.join(d, f)))

    def write(self, into, r):
        """Writes a copy into the new directory `into` with one change by `r`, or none. Returns what it was."""
        f = r.choice(self.files) if r else self.files[0]
        b, what = open(f, 'rb').read(), ''
        if r: b, what = damage(b, r)
        if self.form == 'table':
            shutil.copytree(self.path, os.path.join(into, self.path))
            to = os.path.join(into, f)
        else:
            to = os.path.join(into, f'f.{self.form}' + ('.gz' if f.endswith('.gz') else ''))
            os.makedirs(into)
        with open(to, 'wb') as out: out.write(b)
        if self.form in ('orc', 'avro'):
            place = os.path.join(into, 't')
            os.makedirs(place + '/metadata')
            given = {'m0.avro': seeds.manifest([seeds.entry(to, self.form.upper(), self.count, len(b))]), 'version-hint.text': b'1'}
            given['snap.avro'] = seeds.listed([(place + '/metadata/m0.avro', len(given['m0.avro']), 0)])
            snapshot = {'sequence-number': 2, 'snapshot-id': 1, 'timestamp-ms': 1700000000000, 'summary': {'operation': 'append'}, 'manifest-list': place + '/metadata/snap.avro', 'schema-id': 0}
            given['v1.metadata.json'] = seeds.metadata(2, **{'location': place, 'snapshots': [snapshot], 'schemas': [{**self.schema, 'schema-id': 0}], 'last-column-id': 9999, 'partition-specs': [{'spec-id': 0, 'fields': []}],
                                                             'properties': {'schema.name-mapping.default': json.dumps(names(self.schema))}})
            for name, x in given.items():
                with open(f'{place}/metadata/{name}', 'wb') as out: out.write(x)
        return to, (os.path.basename(f) + ': ' if self.form == 'table' else '') + what

    def ours(self, d, f):
        at = self.path if self.form == 'table' else d + '/t' if self.form in ('orc', 'avro') else f
        return run([BIN, '--no-init', '--memory', '1000', '--verify-files', f"SELECT * FROM '{at}'"], d)

    def duck(self, d, f):
        if self.form in ('orc', 'avro'): return 'error', 'not asked'
        of = f"iceberg_scan('{self.path}')" if self.form == 'table' else f"'{f}'"
        return run(['duckdb', '-csv', '-c', f'SET threads = 1; {"LOAD iceberg; " if self.form == "table" else ""}SELECT * FROM {of}'], d)

def main():
    global BIN
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('bin'); a.add_argument('form', choices=['parquet', 'csv', 'json', 'orc', 'avro', 'table']); a.add_argument('files', nargs='+')
    a.add_argument('--rounds', type=int, default=20); a.add_argument('--seed', type=int, default=1); a.add_argument('--keep')
    o = a.parse_args(); BIN = os.path.abspath(o.bin)
    work = os.path.abspath(o.keep or tempfile.mkdtemp())
    # `alike` has those that DuckDB reads as iceblood does while they are sound.
    count, sound, alike = collections.Counter(), {}, set()
    sources = []
    for f in o.files:
        try: sources.append(Source(o.form, f))
        except Exception as e: print(f'left out {f}: {type(e).__name__} {str(e)[:100]}')

    def one(s, k):
        d = os.path.join(work, f'{s.name}-{o.seed}-{k}')
        shutil.rmtree(d, ignore_errors=True)
        f, what = s.write(d, None if k is None else random.Random(f'{o.seed} {k} {s.name}'))
        kind, text = s.ours(d, f)
        if k is None: return kind, text, rows(s.duck(d, f)[1]) == rows(text)
        why = ''
        if kind == 'CRASH': why = text
        elif kind == 'rows' and (text == sound[s] or rows(text) == rows(sound[s])): kind = 'same'
        elif kind == 'rows':
            dk, dt = s.duck(d, f)
            ok, ot = other(s.form, f) if s.form in OTHER else ('error', 'not asked')
            kind = 'as others' if ok == 'rows' or dk == 'rows' and s not in alike else 'alone' if s.form in OTHER or s in alike else 'nobody to ask'
            if dk == 'rows' and s in alike: kind = 'as DuckDB' if rows(dt) == rows(text) else 'unlike DuckDB'
            if kind == 'alone' and re.search(VALUES, dt + ot, re.I): kind = 'odd values'
            why = f'DuckDB: {"reads it" if dk == "rows" else dt[:150]} | Arrow or fastavro: {"reads it" if ok == "rows" else ot[:150]}'
        if kind in ('same', 'error', 'as DuckDB', 'as others'): shutil.rmtree(d)
        return kind, d, what, why
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for s, (kind, text, both) in zip(sources, pool.map(lambda s: one(s, None), sources)):
            if kind == 'rows' and both: alike.add(s)
            if kind == 'rows': sound[s] = text
            else: print(f'not read when sound: {s.path}: {text[:200]}')
        print(f'{len(sound)} of {len(o.files)} can be read', flush=True)
        for kind, d, what, why in pool.map(lambda j: one(*j), [(s, k) for k in range(o.rounds) for s in sources if s in sound]):
            count[kind] += 1
            if kind in ('CRASH', 'alone', 'unlike DuckDB'): print(f'{kind} {d}: {what}\n    {why}', flush=True)
    print(dict(count))
    sys.exit(bool(count['CRASH'] + count['alone']))

if __name__ == '__main__': main()
