"""Random queries whose results are large enough to be sent while they run: the rows are those of the same query when it is sorted, which
is only sent once it is done, and those of DuckDB. streamed.py ICEBLOOD SEED SECONDS"""
import collections, http.client, os, random, socket, subprocess, sys, tempfile, threading, time
import duckdb, pyarrow as pa, pyarrow.parquet as pq

BIN, SEED, SECONDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
seen, wrong = collections.Counter(), 0
folder, temp = tempfile.mkdtemp(prefix='streamed-'), tempfile.mkdtemp(prefix='streamed-')
r = random.Random(SEED); duck = duckdb.connect(); duck.execute("SET TimeZone='UTC'; SET threads=2")


def bad(what, got=''):
    global wrong
    wrong += 1; print('WRONG', what, str(got)[:900], flush=True)


# Numbers near the ends of their types, text of every length, nulls, nested values.
duck.execute(f"""CREATE TABLE t AS SELECT range AS k, CASE WHEN h % 11 = 0 THEN NULL ELSE (h % 4294967296 - 2147483648)::INTEGER END AS i,
  CASE WHEN h % 50021 = 0 THEN 9223372036854775807 - h % 3 WHEN h % 50023 = 0 THEN -9223372036854775807 + h % 3 ELSE (h % 2000000)::BIGINT END AS b, (h % 199999999 - 99999999)::DECIMAL(9, 0) / 100 AS dx, ((h % 1999999999)::DECIMAL(18, 4)) AS n18,
  (h::DECIMAL(20, 0) * 1000003)::DECIMAL(30, 3) AS n30, CASE WHEN h % 97 = 0 THEN 'nan'::DOUBLE WHEN h % 89 = 0 THEN 'inf'::DOUBLE ELSE h % 100000 / 8.0 END AS f, h % 3 = 0 AS o,
  DATE '2020-01-01' + (h % 3000)::INTEGER AS d, TIMESTAMP '2020-01-01' + INTERVAL (h % 90000000) MILLISECOND AS ts, (TIMESTAMP '2020-01-01' + INTERVAL (h % 90000000) MILLISECOND)::TIMESTAMPTZ AS tz,
  CASE WHEN h % 13 = 0 THEN NULL WHEN h % 1009 = 0 THEN repeat('lang é ', (h % 900)::INTEGER) ELSE 's' || h % 700 END AS s, CASE WHEN h % 7 = 0 THEN NULL ELSE [h % 5, NULL, h % 3]::INTEGER[] END AS l,
  {{'x': (h % 100)::INTEGER, 'y': 'y' || h % 9}} AS st, (h % 1000)::INTEGER AS g FROM (SELECT range, (hash(range + {SEED * 1000003}) % 9007199254740993)::BIGINT AS h FROM range({r.choice([140_000, 200_000, 260_000])}))""")
duck.execute('ALTER TABLE t ALTER dx TYPE DECIMAL(9, 2)')
duck.execute('CREATE TABLE u AS SELECT k * 2 AS k, i AS i2, s AS s2, g AS g FROM t WHERE k % 3 < 2')
for x in 'tu': duck.execute(f"COPY {x} TO '{folder}/{x}.parquet' (ROW_GROUP_SIZE {r.choice([2048, 10000, 122880])})")
tables = f'{folder}/tables'; os.mkdir(tables)
for x in 'tu': subprocess.run([BIN, '--folder', tables, f"CREATE TABLE {x} AS SELECT * FROM read_parquet('{folder}/{x}.parquet')"], check=True, capture_output=True)
subprocess.run([BIN, '--folder', tables, "CREATE TABLE w AS SELECT k, s FROM t"], check=True, capture_output=True)
with socket.socket() as s: s.bind(('127.0.0.1', 0)); PORT = s.getsockname()[1]
server = subprocess.Popen([BIN, 'serve', '--folder', tables, '--temp', temp, '--listen', f'127.0.0.1:{PORT}', '--no-init', '--allow-writes', '--memory', str(r.choice([100, 1000])), '--queries', '2'], stderr=open(f'{folder}/log', 'w'))
for _ in range(200):
    try: socket.create_connection(('127.0.0.1', PORT), 1).close(); break
    except OSError: time.sleep(.05)


class Refused(Exception): pass


def begin(sql, method='POST', path='/v1/query', **headers):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=100); c.request(method, path, sql, headers); a = c.getresponse()
    if a.status != 200: raise Refused(f'{a.status} {a.read().decode()[:300]}')
    return c, a


def fetch(sql, streams=1, codecs='', tx=None):
    """The rows, and whether they were sent while the query ran."""
    h = {'Iceblood-Max-Streams': str(streams), 'Accept': f'application/vnd.apache.arrow.stream; codecs="{codecs}"', **({'Iceblood-Transaction': tx} if tx else {})}
    c, a = begin(sql, **h); n, id, rows = int(a.headers['Iceblood-Streams']), a.headers['Iceblood-Query-Id'], a.headers['Iceblood-Rows']; parts = [None] * n
    def take(k, a):
        try: x = pa.ipc.open_stream(a); parts[k] = x.read_all(); assert a.read() == b''
        except Exception as e: parts[k] = e
    ts = [threading.Thread(target=lambda k: take(k, begin(None, 'GET', f'/v1/query/{id}/{k}')[1]), args=(k,)) for k in range(1, n)]
    for t in ts: t.start()
    take(0, a)
    for t in ts: t.join()
    for p in parts:
        if not isinstance(p, pa.Table): raise Refused(f'stream: {type(p).__name__} {p}')
    seen['streams'] += n; seen['batches'] += sum(p.column(0).num_chunks for p in parts if p.num_columns)
    out = pa.concat_tables(parts)
    if rows is not None and int(rows) != out.num_rows: bad('Iceblood-Rows', (rows, out.num_rows))
    return out, rows is None


NUM = ['k', 'i', 'b', 'dx', 'n18', 'n30', 'g']
def number(depth=0):
    if depth > 2 or r.random() < .35: return r.choice(NUM)
    a, b = number(depth + 1), number(depth + 1)
    return r.choice([lambda: f'({a} + {r.choice([1, -7, 2147483647])})', lambda: f'({a} % 1000 + {b} % 1000)', lambda: f'({a} % 100000 * 3)', lambda: f'coalesce({a}, 0)', lambda: f'(CASE WHEN o THEN {a} ELSE {a} END)', lambda: f'least({a}, {a})',
                     lambda: f'abs({a} % 77)', lambda: f'({r.choice(["k", "g", "i"])} * {r.choice(["2", "g", "1.5", "0.01"])})', lambda: f'(-{r.choice(["k", "i", "g", "dx", "n18"])})', lambda: '(i::BIGINT * i::BIGINT)', lambda: '(b // 3)', lambda: '(dx * dx)', lambda: '(n18 + n18)', lambda: '(dx + k % 100)', lambda: '(k + 1)::HUGEINT', lambda: 'k::INTEGER', lambda: '(g::TINYINT % 5)' if False else '(g % 100)::TINYINT', lambda: 'k::UBIGINT', lambda: '(n30 % 1000)::DECIMAL(12, 1)'])()


def item():
    return r.choice([number, number, lambda: r.choice(['f', 'o', 'd', 'ts', 'tz', 's', 'l', 'st', 'st.x', 'NULL', "'x'", '1', 'l[1]', 'f / 2', "s || '!'", 'length(s)', 'd + 1', 'ts + INTERVAL 1 DAY', 'ts::DATE', 'tz::VARCHAR', 'year(d)', "date_trunc('month', ts)", 'ts::TIMESTAMP_NS', '[k, g]', "{'a': k, 'b': [s]}", 'upper(s)', 'o AND g > 5', 'f::VARCHAR', 'k::DOUBLE', 'md5(s)', 'map([g], [s])', 'd::TIMESTAMP', 's::BLOB', "INTERVAL (g) MINUTE", 'row_number() OVER (PARTITION BY g ORDER BY k)' if r.random() < .3 else 'g'])])()


def where(): return r.choice(['', '', ' WHERE g < 900', ' WHERE k % 10 <> 3', ' WHERE s IS NOT NULL', " WHERE s LIKE 's1%' OR o", ' WHERE b < 1000000', ' WHERE i > 0', ' WHERE k > 5000 AND f IS NOT NULL', ' WHERE d < DATE \'2027-01-01\''])


def query():
    """A query with columns c0, c1, .. of which `key` says how to sort them."""
    n = r.randint(1, 6); k = r.randrange(11); items = [item() for _ in range(n)]
    named = lambda xs: ', '.join(f'{x} AS c{j}' for j, x in enumerate(xs))
    simple = lambda: f'SELECT {named(items)} FROM t{where()}'
    if k <= 3: return simple()
    if k == 4: return f'{simple()} UNION ALL {simple()}'
    if k == 5: return f"SELECT t.k AS c0, {r.choice(['i2', 's2', 'coalesce(i2, 0)', 't.g + u.g', 'i2 + t.i', 'u.k * 2'])} AS c1, t.s AS c2 FROM t {r.choice(['', 'LEFT ', 'FULL ', 'RIGHT '])}JOIN u ON t.k = u.k{r.choice(['', ' AND t.g < 500'])}"
    if k == 6: return f"SELECT k {r.choice(['', '% 200000'])} AS c0, {r.choice(['count(*)', 'sum(i)', 'max(b)', 'min(s)', 'sum(dx)', 'max(n18)', 'min(d)', 'max(l)', 'bool_or(o)', 'avg(i)', 'count(DISTINCT g)'])} AS c1 FROM t{where()} GROUP BY 1"
    if k == 7: return f"SELECT k AS c0, unnest({r.choice(['l', '[1, g]', '[s, NULL]', 'range(g % 4)'])}) AS c1 FROM t{where()}"
    if k == 8: return f'WITH q AS ({simple()}) SELECT * FROM q UNION ALL SELECT * FROM q'
    if k == 9: return f'SELECT DISTINCT {named(items[:3])} FROM t{where()}'
    return f'SELECT * FROM (SELECT {named(items)}, k AS kk FROM t) x WHERE kk % 7 <> 2 {r.choice(["", "UNION ALL SELECT * FROM (SELECT " + named(items) + ", k AS kk FROM t WHERE k < 5) y"])}'


def table_of(t, name):
    """Registers a result as texts in DuckDB, so that types that it can't sort or compare do no harm."""
    duck.register('raw', t); duck.execute(f'CREATE OR REPLACE TEMP TABLE {name} AS SELECT * FROM raw'); duck.unregister('raw')


def same(a, b, what, q):
    kinds = [duck.execute(f"SELECT data_type FROM duckdb_columns() WHERE table_name = '{x}' ORDER BY column_index").fetchall() for x in (a, b)]
    cols = [x[0] for x in duck.execute(f"SELECT column_name FROM duckdb_columns() WHERE table_name = '{a}' ORDER BY column_index").fetchall()]
    def read(kind, o, c):
        if o[0] == kind[0] or 'STRUCT' in kind[0] or '[]' in kind[0] or 'MAP' in kind[0]: return f'"{c}"::VARCHAR'
        if 'DOUBLE' in (o[0], kind[0]): return f'"{c}"::DOUBLE::VARCHAR'
        if 'INT' in kind[0] or 'DECIMAL' in kind[0]: return f'"{c}"::DECIMAL(38, 6)::VARCHAR' if 'DECIMAL' in (o[0] + kind[0]) else f'"{c}"::HUGEINT::VARCHAR'
        return f'"{c}"::VARCHAR'
    xs, ys = [', '.join(read(k, o, c) for k, o, c in zip(kinds[i], kinds[1 - i], cols)) for i in (0, 1)]
    sums = [duck.execute(f'SELECT count(*), sum(hash({v})::HUGEINT) FROM {w}').fetchall() for v, w in ((xs, a), (ys, b))]
    if sums[0] == sums[1]: return True
    x = duck.execute(f'(SELECT {xs} FROM {a} EXCEPT ALL SELECT {ys} FROM {b}) LIMIT 3').fetchall(); y = duck.execute(f'(SELECT {ys} FROM {b} EXCEPT ALL SELECT {xs} FROM {a}) LIMIT 3').fetchall()
    if x or y: bad(f'{what}: {q}', f'\n  streamed only {str(x)[:300]}\n  other only {str(y)[:300]}'); return False
    return True


spent = collections.Counter()
end = time.time() + SECONDS
while time.time() < end and server.poll() is None:
    q = query(); streams, codecs = r.choice([1, 1, 2, 3, 8, 16]), r.choice(['', 'lz4', 'zstd', 'zstd, lz4']); tx = None
    try: theirs = duck.sql(q).to_arrow_table()
    except duckdb.Error as e: theirs = str(e)
    if r.random() < .15:
        c, a = begin(None, path='/v1/transaction'); import json; tx = json.loads(a.read())['id']; seen['in transactions'] += 1
    t0 = time.time()
    try: ours, early = fetch(q, streams, codecs, tx)
    except Refused as e:
        seen['refused'] += 1
        if not isinstance(theirs, str): (bad if 'stream:' in str(e) or '500' in str(e)[:4] else lambda *x: seen.update({'refused by us only': 1}) or print('refused', q[:200], str(e)[:200]))(f'refused: {q}', e)
        ours = None
    finally:
        if tx: begin(None, path='/v1/transaction/rollback', **{'Iceblood-Transaction': tx})
    seen['queries'] += 1; spent['first'] += time.time() - t0; t0 = time.time()
    if ours is None: continue
    seen['streamed'] += early; seen['rows'] += ours.num_rows
    try: whole, late = fetch(f'SELECT * FROM ({q}) ORDER BY ALL', 1)
    except Refused as e: print('refused when sorted', q[:200], str(e)[:200]); whole = None; seen['sorted refused'] += 1
    spent['sorted'] += time.time() - t0; t0 = time.time()
    try:
        table_of(ours, 'a')
        if whole is not None:
            if late: bad('a sorted result was streamed', q)
            if whole.schema != ours.schema: seen['other schemas'] += 1; print('schema', q[:300], '\n   ', [(x.name, str(x.type), str(y.type)) for x, y in zip(ours.schema, whole.schema) if x != y][:4])
            table_of(whole, 'b'); same('a', 'b', 'not as sorted', q)
        if isinstance(theirs, str): seen['refused by DuckDB only'] += 1; continue
        table_of(theirs, 'c'); same('a', 'c', 'not as DuckDB', q)
        spent['compared'] += time.time() - t0
    except duckdb.Error as e: seen['not compared'] += 1; print('not compared', q[:200], str(e)[:200])

if server.poll() is not None: bad('the server ended', server.returncode)
# Rows that a change returns, large and in a transaction.
for sql, want in (('DELETE FROM w WHERE k % 2 = 0 RETURNING k, s', 'SELECT k, s FROM t WHERE k % 2 = 0'), ("UPDATE w SET s = 'new' WHERE k % 3 <> 0 RETURNING k, s", "SELECT k, 'new' AS s FROM t WHERE k % 3 <> 0"), ("INSERT INTO w SELECT k, s FROM t RETURNING k, s", 'SELECT k, s FROM t')):
    import json
    tx = json.loads(begin(None, path='/v1/transaction')[1].read())['id']
    try:
        got, early = fetch(sql, 3, 'lz4', tx); table_of(got, 'a'); table_of(duck.sql(want).to_arrow_table(), 'c'); same('a', 'c', 'RETURNING', sql); seen['RETURNING'] += 1; seen['RETURNING streamed'] += early
        begin(None, path='/v1/transaction/rollback', **{'Iceblood-Transaction': tx})
        if fetch('SELECT count(*) AS n FROM w')[0]['n'][0].as_py() != duck.execute('SELECT count(*) FROM t').fetchall()[0][0]: bad('a rollback', sql)
    except Refused as e: bad(f'refused: {sql}', e)
time.sleep(1); left = [f for _, _, fs in os.walk(temp) for f in fs if 'flow' in f]
if left: bad('files left', left[:5])
server.terminate(); server.wait(20); print(dict(spent)); print(dict(seen), f'{wrong} wrong'); sys.exit(bool(wrong))
