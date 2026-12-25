"""parquet-testing's variants: plain ones, shredded ones with the value each stands for, and damaged ones.

    python3 variants.py path/to/iceblood

The values are decoded here by variant_bytes.py from the binary form that comes with each file. Plain and damaged variants have no
annotation in Parquet, so they are read as a column of an Iceberg table of version 3.
"""
import datetime, glob, json, math, os, sys, tempfile
from decimal import Decimal
import pyarrow as pa, pyarrow.parquet as pq
import corpora
from variant_bytes import keys, value
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'variant'))
from tab import table

BIN = os.path.abspath(sys.argv[1]); ROOT = corpora.fetch('apache/parquet-testing')
TYPES = {'null': 'VARIANT_NULL', 'int8': 'INT8', 'int16': 'INT16', 'int32': 'INT32', 'int64': 'INT64', 'float': 'FLOAT', 'double': 'DOUBLE', 'date': 'DATE', 'binary': 'BLOB', 'string': 'VARCHAR', 'uuid': 'UUID',
         'time': 'TIME_MICROS', 'timestamp': 'TIMESTAMP_MICROS', 'timestamptz': 'TIMESTAMP_MICROS_TZ', 'timestamp_ns': 'TIMESTAMP_NANOS', 'timestamptz_ns': 'TIMESTAMP_NANOS_TZ'}
PARTS = ['v', 'v::varchar', 'v.a', 'v[1]', 'variant_keys(v)', 'count(distinct v)']


def kind(v):
    t, x = v
    if t == 'bool': return 'BOOL_TRUE' if x else 'BOOL_FALSE'
    if t.startswith('decimal'): return f"DECIMAL({ {'4': 9, '8': 18, '16': 38}[t[7:]]}, {-x.as_tuple().exponent})"
    if t == 'array': return f'ARRAY({len(x)})'
    if t == 'object': return f"OBJECT({', '.join(sorted(x))})"
    return TYPES[t]


def moment(t, x):
    per = 10 ** 9 if t.endswith('_ns') else 10 ** 6; s, f = divmod(x, per)
    d = datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=s)
    return f"{d}{('.' + str(f).zfill(len(str(per)) - 1)).rstrip('0').rstrip('.')}{'+00' if 'tz' in t else ''}"


def plain(v):
    """The value as to_json gives it, numbers aside."""
    t, x = v
    if t == 'object': return {k: plain(p) for k, p in x.items()}
    if t == 'array': return [plain(p) for p in x]
    if t == 'date': return str(datetime.date(1970, 1, 1) + datetime.timedelta(days=x))
    if t.startswith('timestamp'): return moment(t, x)
    if t == 'time': return moment(t, x)[11:]
    if t == 'uuid': return '-'.join([x[:8], x[8:12], x[12:16], x[16:20], x[20:]])
    if t == 'binary': return ''.join(chr(b) if 32 <= b < 127 and b not in b'\'"\\' else f'\\x{b:02X}' for b in bytes.fromhex(x))
    return x


def alike(a, b):
    if isinstance(a, dict) and isinstance(b, dict): return a.keys() == b.keys() and all(alike(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list): return len(a) == len(b) and all(map(alike, a, b))
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None or isinstance(a, str) or isinstance(b, str): return type(a) == type(b) and a == b
    return (float(a) if isinstance(b, float) else a) == b and math.copysign(1, a) == math.copysign(1, b)


def same(got, want):
    if want is None or want[0] == 'null': return got[1] == 'NULL'
    return got[0] == kind(want) and alike(json.loads(got[1], parse_float=Decimal), plain(want))


def main():
    right = refused = 0; bad = []
    def check(name, sql, want):
        nonlocal right, refused
        try: names, got = corpora.ask(BIN, sql)
        except corpora.Crash as e: bad.append(f'CRASH  {name}: {e}'); return
        if want == 'an error':
            if names is None: refused += 1
            else: bad.append(f'ANSWERED, should be refused  {name}: {str(got)[:200]}')
        elif names is None: bad.append(f'REFUSED  {name}: {got}')
        elif len(got) == len(want) and all(map(same, got, want)): right += 1
        else: bad.append(f'WRONG  {name}: got {str(got)[:300]}, expected {str(want)[:300]}')
    def read(path):
        b = open(path, 'rb').read(); names, at = keys(b); return value(b, names, at)
    for c in json.load(open(ROOT + '/shredded_variant/cases.json')):
        if 'parquet_file' not in c: continue
        fs = c.get('variant_files') or [c.get('variant_file')]
        check(f"shredded case {c['case_number']}", f"select variant_typeof(var), to_json(var) from '{ROOT}/shredded_variant/{c['parquet_file']}' order by id",
              'an error' if 'error_message' in c else [f and read(f'{ROOT}/shredded_variant/{f}') for f in fs])
    with tempfile.TemporaryDirectory(prefix='variants-') as d:
        def stored(name, rows):
            t = pa.struct([pa.field('metadata', pa.binary(), False), pa.field('value', pa.binary(), False)])
            pq.write_table(pa.table({'id': list(range(len(rows))), 'v': pa.array(rows, t)}), f'{d}/{name}.parquet')
            table(f'{d}/{name}', [{'id': 1, 'name': 'id', 'type': 'long', 'required': False}, {'id': 2, 'name': 'v', 'type': 'variant', 'required': False}], [f'{d}/{name}.parquet'])
            return f"'{d}/{name}'"
        for f in sorted(glob.glob(ROOT + '/variant/*.metadata')):
            name = os.path.basename(f)[:-9]; m, v = open(f, 'rb').read(), open(f[:-8] + 'value', 'rb').read()
            check('plain ' + name, f"select variant_typeof(v), to_json(v) from {stored(name, [{'metadata': m, 'value': v}])}", [value(v, keys(m)[0])])
        for f in sorted(glob.glob(ROOT + '/bad_data/variants/*.parquet')):
            t = stored('bad_' + os.path.basename(f)[:-8], pq.read_table(f).to_pylist())
            for p in PARTS: check(f'damaged {os.path.basename(f)}, {p}', f'select {p} from {t}', 'an error')
    print('\n'.join(bad + [f'{right} right, {refused} refused as they should be, {len(bad)} wrong']))
    sys.exit(bool(bad))


main()
