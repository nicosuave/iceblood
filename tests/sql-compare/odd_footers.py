"""odd_footers.py BIN SEED N: totals, bounds, filters and top rows of Parquet files whose footers other writers might have left: without statistics in
some row groups or columns, without null counts or one of the bounds, with bounds that are only near and say so, with the older names of the bounds, or
without page indexes and column orders. Columns have NaN, -0.0, only NULLs and the ends of BIGINT, whose sums need more than 64 bits. DuckDB reads the
same rows from files as they were. Then files are cut short, which must be an error, never an answer."""
import csv, io, math, os, random, shutil, struct, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice; db = duckdb.connect()
T = tempfile.TemporaryDirectory(prefix='odd-footers-'); D = T.name


class Thrift:
    """The compact protocol, as far as footers need it: a struct is a dict of field numbers to (type, value), a list is (type, values)."""
    def __init__(t, b): t.b, t.i = b, 0
    def varint(t):
        n = s = 0
        while True:
            x = t.b[t.i]; t.i += 1; n |= (x & 127) << s; s += 7
            if x < 128: return n
    def value(t, k):
        if k in (1, 2): return k == 1
        if k == 3: t.i += 1; return t.b[t.i - 1]
        if k in (4, 5, 6): return t.varint()
        if k == 7: t.i += 8; return t.b[t.i - 8:t.i]
        if k == 8: n = t.varint(); t.i += n; return t.b[t.i - n:t.i]
        if k == 9:
            h = t.b[t.i]; t.i += 1; n = h >> 4 if h >> 4 < 15 else t.varint()
            return h & 15, [t.value(3 if h & 15 in (1, 2) else h & 15) for _ in range(n)]
        out, at = {}, 0
        while (h := t.b[t.i]):
            t.i += 1
            if h >> 4: at += h >> 4
            else: z = t.varint(); at = (z >> 1) ^ -(z & 1)
            out[at] = (h & 15, t.value(h & 15))
        t.i += 1
        return out

def varint(n):
    out = b''
    while n > 127: out += bytes([n & 127 | 128]); n >>= 7
    return out + bytes([n])

def written(k, v):
    if k in (1, 2): return b''
    if k == 3: return bytes([v])
    if k in (4, 5, 6): return varint(v)
    if k == 7: return v
    if k == 8: return varint(len(v)) + v
    if k == 9: return (bytes([len(v[1]) << 4 | v[0]]) if len(v[1]) < 15 else bytes([0xf0 | v[0]]) + varint(len(v[1]))) + b''.join(written(3 if v[0] in (1, 2) else v[0], x) for x in v[1])
    out, at = b'', 0
    for f, (t, x) in sorted(v.items()):
        if t in (1, 2): t = 1 if x else 2
        out += (bytes([f - at << 4 | t]) if 0 < f - at < 16 else bytes([t]) + varint(f << 1)) + written(t, x); at = f
    return out + b'\0'


def odd(path, to):
    """Writes the file at `path` to `to` with another footer."""
    b = open(path, 'rb').read(); n = struct.unpack('<I', b[-8:-4])[0]
    m = Thrift(b[-8 - n:-8]).value(12)
    assert written(12, m) == b[-8 - n:-8]
    share = C([0, .1, .5, 1])
    for g in m[4][1][1]:
        for c in g[1][1][1]:
            md = c[3][1]
            if R.random() < .3: [c.pop(f, None) for f in (4, 5, 6, 7)]
            if 12 not in md or R.random() >= share: continue
            st, how, kind = md[12][1], C(['none', 'no nulls', 'no max', 'no min', 'near', 'near', 'old', 'empty']), md[1][1] >> 1
            if how == 'none': del md[12]
            elif how == 'empty': md[12] = (12, {})
            elif how == 'no nulls': st.pop(3, None)
            elif how == 'no max': st.pop(5, None); st.pop(1, None)
            elif how == 'no min': st.pop(6, None); st.pop(2, None)
            elif how == 'near' and kind in (1, 2) and 5 in st and md[3][1][1][0].decode() in SIGNED:
                f = '<i' if kind == 1 else '<q'; most = 2 ** (31 if kind == 1 else 63)
                lo, hi = struct.unpack(f, st[6][1])[0], struct.unpack(f, st[5][1])[0]
                st[6] = (8, struct.pack(f, max(lo - R.randrange(9), -most))); st[5] = (8, struct.pack(f, min(hi + R.randrange(9), most - 1)))
                st[7], st[8] = (1, False), (1, False); st.pop(1, None); st.pop(2, None)
            elif how == 'old' and 5 in st and md[3][1][1][0].decode() in SIGNED: st[1], st[2] = st.pop(5), st.pop(6); st.pop(7, None); st.pop(8, None)
    if R.random() < .2: m.pop(7, None)
    f = written(12, m)
    open(to, 'wb').write(b[:-8 - n] + f + struct.pack('<I', len(f)) + b'PAR1')

SIGNED = {'i', 'a', 'big', 'd', 'ts', 'm', 'none'}
COLS = dict(i='BIGINT', a='INTEGER', big='BIGINT', d='DATE', ts='TIMESTAMP', m='DECIMAL(9,2)', none='BIGINT', x='DOUBLE', r='FLOAT', u='UBIGINT', s='VARCHAR', b='BOOLEAN')
def folder(k):
    here, there = f'{D}/plain{k}', f'{D}/odd{k}'; os.mkdir(here); os.mkdir(there)
    wild = R.random() < .5
    for j in range(C([1, 3, 12])):
        h = lambda q, m: f'(hash(i, {SEED + k * 100 + j * 10}, {q}) % {m})::BIGINT'
        nul = lambda q, e: f'CASE WHEN {h(q, C([2, 9, 9, 1000]))} > 0 THEN {e} END'
        n = C([1, 300, 20000, 60000])
        reals = f"CASE {h(20, 400 if wild else 10 ** 6)} WHEN 0 THEN 'nan'::DOUBLE WHEN 1 THEN '-inf'::DOUBLE WHEN 2 THEN -0.0::DOUBLE WHEN 3 THEN 0.0::DOUBLE ELSE {h(21, 4000)} / 4.0 - {C([500, 0, 1000])} END"
        db.execute(f"""COPY (SELECT i + {j * 1000} i, {nul(1, h(2, 500) + '::INT - 200')} a, {nul(3, f"CASE {h(4, 50 if wild else 10 ** 9)} WHEN 0 THEN 9223372036854775807 WHEN 1 THEN -9223372036854775808 ELSE {h(5, 10 ** 15)} END")} big,
          {nul(6, f"DATE '1969-06-01' + {h(7, 900)}::INT")} d, {nul(8, f"TIMESTAMP '1969-12-01' + INTERVAL 1 MINUTE * {h(9, 90000)}")} ts, {nul(10, h(11, 90000) + '::DECIMAL(9,2) / 100')}::DECIMAL(9,2) m, NULL::BIGINT AS "none",
          {nul(12, reals)} x, ({nul(13, reals)})::FLOAT r, {nul(14, f"CASE WHEN {h(15, 90)} = 0 THEN 18446744073709551615 ELSE {h(16, 1000)} END::UBIGINT")} u,
          {nul(17, f"'k' || {h(18, 300)} || CASE WHEN {h(19, 9)} = 0 THEN 'é' || repeat('z', 80) ELSE '' END")} s, i % 3 = 0 b FROM range({n}) r(i)) TO '{here}/{j}.parquet' (ROW_GROUP_SIZE {C([2048, 10000, 60000])}, COMPRESSION {C(['snappy', 'zstd', 'uncompressed'])}, PARQUET_VERSION {C(['V1', 'V2'])})""")
        odd(f'{here}/{j}.parquet', f'{there}/{j}.parquet')
    return f"'{here}/*.parquet'", f"'{there}/*.parquet'"

def told():
    c = C(list(COLS))
    e = C([c, c, c] + {'d': ['d::TIMESTAMP', 'year(d)', "date_trunc('month', d)", 'd + 3', 'd::VARCHAR'], 'ts': ['ts::DATE', 'epoch_ms(ts)', "date_trunc('week', ts)", 'hour(ts)'], 'a': ['a::DOUBLE', '-a', 'a * 2', 'make_date(a)', 'abs(a)'],
                       'big': ['big // 7', 'big::DOUBLE'], 'm': ['m::INT', 'm * 2'], 'i': ['i % 7', '100 - i']}.get(c, []))
    aggs = [f'min({e})', f'max({e})', f'min({e})', f'max({e})', f'count({e})', 'count(*)']
    if c in ('i', 'a', 'big', 'm', 'u', 'none'): aggs += [f'sum({c})', f'sum({c})', f'avg({c})']
    if c in ('x', 'r'): aggs += [f'sum({c}) FILTER (WHERE abs({c}) < 5000)', f'count(*) FILTER (WHERE {c} > 100)', f'count(DISTINCT {c})']
    return C(aggs)
def cond():
    c = C(list(COLS)); op = C(['<', '>', '=', '<=', '>=', '<>', 'IS NULL', 'IS NOT NULL'])
    if op.startswith('IS'): return f'{c} {op}'
    return f'{c} {op} ' + {'i': str(R.randrange(20000)), 'a': str(R.randrange(-210, 310)), 'big': C(['9223372036854775807', '-9223372036854775808', '500000000000000', '0']), 'd': f"DATE '19{C([69, 70, 71])}-0{R.randrange(1, 10)}-15'", 'ts': f"TIMESTAMP '19{C([69, 70])}-12-0{R.randrange(1, 10)}'",
        'm': C(['0', '450.5', '899.99']), 'none': '3', 'x': C(['0', '-0.0', "'nan'::DOUBLE", '499.75', '-500']), 'r': C(['0', "'nan'::FLOAT", '1', "'-inf'::FLOAT"]), 'u': C(['0', '18446744073709551615', '999', '9223372036854775808']), 's': C(["'k1'", "'k299'", "'k9é'", "'l'"]), 'b': C(['true', 'false'])}[c]
def query():
    aggs, c = ', '.join(told() for _ in range(C([1, 1, 2, 4, 9]))), C(list(COLS))
    return C([lambda: f'SELECT {aggs} FROM T'] * 4 + [lambda: f'SELECT {aggs} FROM T WHERE {cond()}'] * 3 + [lambda: f'SELECT {aggs} FROM T WHERE {cond()} AND {cond()}', lambda: f'SELECT {aggs} FROM (SELECT * FROM T UNION ALL SELECT * FROM T)',
        lambda: f'SELECT {c} FROM T ORDER BY {c} {C(["", "DESC"])} NULLS {C(["FIRST", "LAST"])} LIMIT {C([1, 5, 100])}', lambda: f'SELECT a % 3 g, {aggs} FROM T GROUP BY g', lambda: f'SELECT count(*) FROM T WHERE {c} = (SELECT max({c}) FROM T)',
        lambda: f'SELECT b, {aggs} FROM T GROUP BY b HAVING count(*) > 1'])()
def norm(v):
    if v is None or v in ('NULL', ''): return ''
    if v in ('True', 'False'): return v.lower()
    try: return v if v.lstrip('-').isdigit() else ('%.9g' % float(v)).replace('-0', '0') if float(v) == 0 else '%.9g' % float(v)
    except ValueError: return v

bad = refused = 0
tables = [folder(k) for k in range(6)]
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'; plain, other = C(tables)
    try: want = sorted([norm(v) for v in r] for r in db.execute(q.replace(' T', ' ' + plain)).fetchall())
    except duckdb.Error as e: want = None
    r = subprocess.run([BIN, '--no-init', *C([[], ['--workers', '1'], ['--workers', '16']]), q.replace(' T', ' ' + other)], capture_output=True, text=True)
    got = sorted([norm(v) for v in x or ['']] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]) if not r.returncode else None
    if r.returncode not in (0, 1): bad += 1; print('CRASH', r.returncode, q, r.stderr[-300:])
    elif want is None or got is None: refused += 1; (want is not None or got is not None) and (print('ONE FAILED', q, other, r.stderr[:200], str(want)[:200]), bad := bad + 1)
    elif got != want: bad += 1; print('BAD', q.replace(' T', ' ' + other), [(x, y) for x, y in zip(got, want) if x != y][:2], len(got), len(want), flush=True)

cut = 0
for _ in range(min(N, 60)):
    src = C(tables)[1][1:-1]; name = C(sorted(os.listdir(os.path.dirname(src)))); b = open(os.path.join(os.path.dirname(src), name), 'rb').read()
    foot = struct.unpack('<I', b[-8:-4])[0] + 8; body = len(b) - foot
    at = R.randrange(4, body) if body > 5 else 4; less = R.randrange(1, at)
    how = C(['end', 'end', 'middle', 'one byte'])
    # The last keeps the footer, whose offsets then point behind what is left of the data.
    open(f'{D}/cut.parquet', 'wb').write(b[:R.randrange(len(b))] if how == 'end' else b[:-1] if how == 'one byte' else b[:at - less] + b[at:] if at - less > 4 else b[:4] + b[-foot:])
    r = subprocess.run([BIN, '--no-init', f"SELECT sum(hash(s)), count(x), max(ts), sum(big) FROM '{D}/cut.parquet'"], capture_output=True, text=True, timeout=60); cut += 1
    if r.returncode not in (0, 1) or r.returncode == 0 and how != 'middle': bad += 1; print('CUT', how, r.returncode, r.stdout[-200:], r.stderr[-300:])
print(f'{SEED}: {N} queries, {cut} cut files, {bad} bad, {refused} refused'); sys.exit(bad > 0)
