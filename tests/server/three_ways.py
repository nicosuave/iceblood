"""three_ways.py ICEBLOOD SEED N: the same random queries and changes over HTTP, PostgreSQL's protocol (text and binary) and Arrow Flight SQL.

Each round makes a table with a column of every type, with NULLs and values at the ends of their ranges. Queries must give equal rows in all of them, equal
Arrow schemas over HTTP and Flight, and PostgreSQL types that fit; queries that fail must fail in all with one SQLSTATE and message. Changes go to
four copies of a table, one over each way, alone and in transactions that commit or roll back; their counts, RETURNING rows and the tables
must stay equal. Then all ways run at once, beside clients that cancel, stop reading and hang up, and every answer must still be right.
Needs pyarrow, adbc-driver-flightsql and psycopg 3."""
import datetime, decimal, http.client, json, os, random, re, socket, struct, subprocess, sys, tempfile, threading, time, uuid
import pyarrow as pa, pyarrow.flight as fl
import adbc_driver_flightsql.dbapi as adbc
import psycopg
from psycopg.types.json import set_json_loads

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
D = decimal.Decimal; decimal.DefaultContext.prec = 100; decimal.setcontext(decimal.DefaultContext)
set_json_loads(lambda s: s.decode() if isinstance(s, bytes) else s)
bad = 0

def port():
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]

def wrong(what, *more):
    global bad; bad += 1; print('BAD', what, *(ascii(m)[:700] for m in more), sep='\n  ', flush=True)

class Failed(Exception):
    """A statement that the server refused: SQLSTATE and message."""

def plain(v):
    """A value as any of the ways would give it."""
    if isinstance(v, (bytes, memoryview, bytearray)): return 'x' + bytes(v).hex()
    if isinstance(v, uuid.UUID): return 'x' + v.hex
    if isinstance(v, bool) or v is None or isinstance(v, str): return v
    if isinstance(v, int): return D(v)
    if isinstance(v, float): return 'nan' if v != v else ('inf' if v > 0 else '-inf') if v in (float('inf'), float('-inf')) else ('float', repr(v))
    if isinstance(v, D): return 'nan' if v.is_nan() else D(v).normalize() if v else D(0)
    if isinstance(v, datetime.datetime): return v.astimezone(datetime.timezone.utc).isoformat() if v.tzinfo else v.isoformat()
    if isinstance(v, (datetime.date, datetime.time)): return v.isoformat()
    if isinstance(v, (list, tuple)): return [plain(x) for x in v]
    if isinstance(v, dict): return {k: plain(x) for k, x in v.items()}
    return repr(v)

def single(x):
    try: return struct.unpack('f', struct.pack('f', x))[0]
    except OverflowError: return x

def rows_of(t): return [tuple(plain(c[i].as_py()) for c in t.columns) for i in range(t.num_rows)]

class Served:
    def __init__(s, folder, *more):
        s.h, s.p, s.f = port(), port(), port(); s.log = tempfile.TemporaryFile()
        s.proc = subprocess.Popen([BIN, 'serve', '--no-init', '--folder', folder, '--listen', f'127.0.0.1:{s.h}', '--pg-listen', f'127.0.0.1:{s.p}', '--flight-listen', f'127.0.0.1:{s.f}', '--allow-writes', '--transactions', '8', *more],
            stdout=s.log, stderr=s.log, env={k: v for k, v in os.environ.items() if k != 'ICEBLOOD_TOKEN'})
        for _ in range(400):
            try: [socket.create_connection(('127.0.0.1', p), 1).close() for p in (s.h, s.p, s.f)]; return
            except OSError: time.sleep(.05)
        raise SystemExit('the server does not start')

class Http:
    def __init__(s, srv): s.srv = srv; s.c = http.client.HTTPConnection('127.0.0.1', srv.h, timeout=120); s.tx = None
    def ask(s, path, q=b'', more={}):
        s.c.request('POST', path, q, {**({'Iceblood-Transaction': s.tx} if s.tx else {}), **more}); r = s.c.getresponse(); return r.status, r.read()
    def table(s, q):
        code, b = s.ask('/v1/query', q.encode())
        if code != 200: e = json.loads(b)['error']; raise Failed(e['sqlstate'], e['message'])
        return pa.ipc.open_stream(b).read_all()
    def run(s, q): t = s.table(q); return rows_of(t), t.schema
    def begin(s): s.tx = json.loads(s.ask('/v1/transaction')[1])['id']
    def end(s, commit): code, b = s.ask('/v1/transaction/' + ('commit' if commit else 'rollback')); s.tx = None; assert code == 200, b
    def close(s): s.c.close()

class Flight:
    def __init__(s, srv): s.c = fl.FlightClient(f'grpc://127.0.0.1:{srv.f}', generic_options=[('grpc.use_local_subchannel_pool', 1)])
    def run(s, q):
        try:
            i = s.c.get_flight_info(fl.FlightDescriptor.for_command(q.encode())); t = s.c.do_get(i.endpoints[0].ticket).read_all()
        except (pa.ArrowException, KeyError, NotImplementedError, ValueError) as e:
            raise Failed(None, re.sub(r'^.*?with message: |\. (gRPC client|Client context|Detail).*$', '', str(e).strip("'\""), flags=re.S)) from None
        if i.schema != t.schema: wrong('the flight\'s schema is not that of its rows', q, i.schema, t.schema)
        return rows_of(t), t.schema
    def close(s): s.c.close()

class Adbc:
    def __init__(s, srv, auto=True): s.c = adbc.connect(f'grpc://127.0.0.1:{srv.f}', autocommit=auto)
    def run(s, q):
        with s.c.cursor() as c:
            try: c.execute(q); t = c.fetch_arrow_table()
            except (adbc.Error, pa.ArrowException, OSError) as e: raise Failed(getattr(e, 'sqlstate', None), str(e)) from None
            return rows_of(t), t.schema
    def begin(s): s.c.adbc_connection.set_autocommit(False)
    def end(s, commit): s.c.adbc_connection.commit() if commit else s.c.adbc_connection.rollback(); s.c.adbc_connection.set_autocommit(True)
    def close(s): s.c.close()

class Pg:
    def __init__(s, srv, binary): s.c = psycopg.connect(f'host=127.0.0.1 port={srv.p} user=me dbname=x', autocommit=True); s.binary = binary
    def run(s, q):
        with s.c.cursor(binary=s.binary) as c:
            try: c.execute(q); s.count = c.rowcount; return ([tuple(plain(v) for v in r) for r in c.fetchall()], [(d.name, d.type_code) for d in c.description]) if c.description else ([], None)
            except psycopg.DatabaseError as e: raise Failed(e.sqlstate, e.diag.message_primary or str(e)) from None
    def begin(s): s.c.execute('begin')
    def end(s, commit): s.c.execute('commit' if commit else 'rollback')
    def close(s): s.c.close()

COLS = {'k': 'bigint', 'b': 'boolean', 'i': 'integer', 'l': 'bigint', 'r': 'real', 'f': 'double', 'd': 'decimal(9,2)', 'e': 'decimal(38,10)', 's': 'varchar', 'z': 'blob', 'a': 'date', 't': 'timestamp', 'w': 'timestamptz', 'u': 'uuid',
        'li': 'integer[]', 'ls': 'varchar[]', 'st': 'struct(x integer, y varchar)', 'm': 'map(varchar, integer)', 'n': 'decimal(18,0)'}
NESTED = {'li', 'ls', 'st', 'm'}
# What PostgreSQL calls the types of Arrow.
def oid_fits(t, oid):
    want = {'bool': {16}, 'int32': {23, 20}, 'int64': {20}, 'float': {700, 701}, 'double': {701, 700}, 'string': {25, 1043, 2950, 705, 114}, 'binary': {17}, 'date32[day]': {1082}, 'null': {25, 705, 23}}.get(str(t))
    if want is None: want = {1700} if pa.types.is_decimal(t) else {1184} if pa.types.is_timestamp(t) and t.tz else {1114} if pa.types.is_timestamp(t) else {1186} if pa.types.is_interval(t) else None
    return want is None or oid in want

def lit(R, c):
    C = R.choice
    if R.random() < .15: return 'null'
    text = lambda: C(["''", "'a'", "'it''s'", "'é😀'", "'a\nb\t\\'", "'{\"q\": 1}'", "'NULL'", "' x '", "'a,b'", "repeat('long ', 300)", f"'v{R.randrange(9)}'"])
    return {'k': lambda: str(R.randrange(99)), 'b': lambda: C(['true', 'false']), 'i': lambda: C(['0', '-1', '2147483647', '-2147483648', str(R.randrange(-50, 50))]), 'l': lambda: C(['9223372036854775807', '-9223372036854775808', str(R.randrange(10 ** 12))]),
        'r': lambda: C(["'nan'", "'inf'", '-0.0', '0.1', '1e30', '3.4028235e38', '1e-40', str(R.random())]) + '::real', 'f': lambda: C(["'nan'", "'-inf'", '-0.0', '0.1', '1e300', '5e-324', '123456789012345678', str(R.random())]) + '::double', 'd': lambda: C(['0', '-0.01', '9999999.99', '12.50']),
        'e': lambda: C(['0', '-0.0000000001', '9999999999999999999999999999.9999999999', '10000', '100.5']) , 's': text, 'z': lambda: C(["''::blob", "'\\x00\\xFF'::blob", f"encode({text()})"]), 'a': lambda: C(["'1970-01-01'", "'0001-01-01'", "'9999-12-31'", "'2024-02-29'", "'1999-12-31'"]) + '::date',
        't': lambda: C(["'1970-01-01 00:00:00'", "'1969-12-31 23:59:59.999999'", "'0001-01-01 00:00:00'", "'9999-12-31 23:59:59.999999'", "'2024-05-06 07:08:09.1'"]) + '::timestamp', 'w': lambda: C(["'1970-01-01 00:00:00+00'", "'1969-12-31 23:59:59.999999+00'", "'2024-05-06 07:08:09.1+05:30'"]) + '::timestamptz',
        'u': lambda: C(["'00000000-0000-0000-0000-000000000000'", "'ffffffff-ffff-ffff-ffff-ffffffffffff'", "'123e4567-e89b-12d3-a456-426614174000'"]) + '::uuid', 'li': lambda: C(['[]', '[1, null, -3]', '[null]', '[2147483647]']) + '::integer[]', 'ls': lambda: C(["[]", "['', null, 'NULL']", "['a\"b', 'c\\d', '{x}', 'é,']"]) + '::varchar[]',
        'st': lambda: C(["{'x': 1, 'y': 'a\"b'}", "{'x': null, 'y': ''}"]) + '::struct(x integer, y varchar)', 'm': lambda: C(["map {'a': 1, 'b': null}", "map {}", "map {'': -1}"]) + '::map(varchar, integer)', 'n': lambda: C(['999999999999999999', '-5', '0'])}[c]()

def query(R, t):
    C = R.choice; cols = R.sample(list(COLS), R.randrange(1, 7))
    def ex(c):
        if R.random() < .5: return c
        return C({'b': ['not b', 'b and i > 0', 'case when b then 1.5 end'], 'i': ['i + 1', 'i / 3', 'i // 3', 'abs(i)', 'i::varchar', 'i % 7', 'i::double', 'i::smallint', '-i'], 'l': ['l + 1', 'l::hugeint * 3', 'l::double', 'l % 10'], 'r': ['r * 2', 'r::double', 'r::varchar', 'r::integer'], 'f': ['f / 3', 'f::varchar', 'sqrt(f)', 'f::decimal(20,3)', 'round(f, 2)'],
            'd': ['d * 2', 'd / 7', 'd::integer', 'd::varchar', 'd * d'], 'e': ['e / 3', 'e::double', 'e::varchar', 'e + 1'], 's': ["s || 'x'", 'length(s)', 'upper(s)', "s = ''", 's::integer', "string_split(s, 'a')", 's[1]', 'nullif(s, \'a\')'], 'z': ['octet_length(z)', 'hex(z)', 'z = \'\'::blob'],
            'a': ['a + 1', 'year(a)', 'a::timestamp', 'a::varchar', "a - date '2000-01-01'", "date_trunc('month', a)", "strftime(a, '%Y/%m')"], 't': ["t + interval 1 day", 't::date', 't::varchar', 'epoch_us(t)', "t - timestamp '2000-01-01'", 't::time', "date_trunc('hour', t)", 't::timestamp_ns'], 'w': ['w::varchar', "w + interval '1 month'", 'epoch(w)', 'w::date'],
            'u': ['u::varchar', "u = '00000000-0000-0000-0000-000000000000'::uuid"], 'li': ['li[1]', 'len(li)', 'li || [7]', 'list_sum(li)', '[li, li]', 'li::varchar'], 'ls': ['ls[2]', "list_contains(ls, '')", 'array_to_string(ls, \'|\')', 'ls::varchar'], 'st': ['st.x', 'st.y', '[st]', "{'q': st, 'z': i}", 'st::varchar'], 'm': ["m['a']", 'map_keys(m)', 'cardinality(m)', 'm::varchar'],
            'k': ['k * 1000000007', 'k::varchar', "interval (k) second", "interval (k) month + interval '1 day 2 hours'", 'k::utinyint', 'null', "k::varchar::json", "{'f': k, 'g': 'a'}", 'k::float'], 'n': ['n + 10', 'n / 3', 'n::bigint', 'sum(n) over ()', 'n::double']}[c])
    some = [f'{ex(c)} as c{j}' for j, c in enumerate(cols)]; cond = C(['true', 'true', 'i > 0', 's is not null', 'k % 3 = 1', f"s = {lit(R, 's')}", 'false', 'f > 0', f"t >= {lit(R, 't')}", 'd < 10'])
    flat = [c for c in cols if c not in NESTED] or ['k']; g = C(flat)
    return C([lambda: f'select {", ".join(some)} from {t} where {cond} order by k, i, s, l, f, e'] * 5 + [lambda: f'select {g}, count(*), min(i), max(s), sum(d), sum(i), avg(l), max(t), min(a) from {t} where {cond} group by {g} order by {g} nulls first', lambda: f'select list({g} order by k, i, s, l) x, count(distinct {g}) from {t} where {cond}',
        lambda: f'select max({g}), min({g}), any_value(k) from {t} where false', lambda: f'select x.k, y.s, y.w from {t} x left join {t} y on x.k = y.k + 1 order by all', lambda: f'select {", ".join(some)} from {t} order by k, i, s, l, f, e limit {R.randrange(4)}', lambda: 'values (1, \'a\', null), (2, null, 1.5) order by 1', lambda: f'describe select {", ".join(some)} from {t}', lambda: f'select no_such from {t}', lambda: f'select 1 frm {t} x y'])()

def same_schema(q, a, b):
    if a != b or any(x.name != y.name or x.type != y.type for x, y in zip(a, b)): wrong('schemas over HTTP and Flight', q, str(a), str(b))

def ask(way, q):
    try: return way.run(q)
    except Failed as e: return e

def compare(ways, q):
    try: h = ask(ways[0], q)
    except (OverflowError, ValueError): return None  # Python has no such moment.
    got = [h] + [ask(w, q) for w in ways[1:]]
    if isinstance(h, Failed):
        for w, g in zip(ways, got):
            # PostgreSQL's states are finer, its numbers may have more digits, and any bad value may be the one that is named.
            if 'more than 38 digits' in h.args[1] and isinstance(w, Pg) and not isinstance(g, Failed): continue
            if not isinstance(g, Failed) or isinstance(w, Pg) and h.args[0][:2] != g.args[0][:2] or re.sub(r"'.*'", '', h.args[1], flags=re.S)[:80] not in re.sub(r"'.*'", '', g.args[1], flags=re.S): wrong(f'refused over HTTP, not so over {type(w).__name__}', q, h, g if isinstance(g, Failed) else g[0][:2])
        return False
    for w, g in zip(ways[1:], got[1:]):
        if isinstance(g, Failed): wrong(f'{type(w).__name__} refuses it', q, g, h[1]); continue
        if isinstance(w, Pg):
            if [n for n, _ in g[1]] != h[1].names: wrong('names over PostgreSQL', q, g[1], h[1].names)
            for f, (_, oid) in zip(h[1], g[1]):
                if not oid_fits(f.type, oid): wrong(f'PostgreSQL type {oid} for {f.type}', q)
            if pg_rows(h[0], h[1]) != pg_rows(g[0], h[1]):
                a, b = next(((x, y) for x, y in zip(pg_rows(h[0], h[1]), pg_rows(g[0], h[1])) if x != y), (len(h[0]), len(g[0]))); wrong(f'rows over PostgreSQL, {"binary" if w.binary else "text"}', q, a, b, str(h[1]))
        else:
            same_schema(q, h[1], g[1])
            if h[0] != g[0]: wrong(f'rows over {type(w).__name__}', q, h[0][:3], g[0][:3])
    return True

def pg_rows(rows, schema):
    """Rows without what the protocols may give differently: structs, maps, intervals, lists of them, and lists of lists, of which PostgreSQL has none that are all empty."""
    odd = lambda t: pa.types.is_nested(t) and not (pa.types.is_list(t) and not pa.types.is_list(t.value_type) and not odd(t.value_type)) or pa.types.is_interval(t)
    # PostgreSQL's text of a real is the shortest one, which reads as another double. Lists of them are lists of doubles in Arrow.
    real = lambda v: [real(x) for x in v] if isinstance(v, list) else ('float', repr(single(float(v[1])))) if isinstance(v, tuple) else v
    keep = [(j, real if f.type == pa.float32() or pa.types.is_list(f.type) else lambda v: v) for j, f in enumerate(schema) if not odd(f.type)]; return [tuple(as_is(r[j]) for j, as_is in keep) for r in rows]

def change(R, t):
    C = R.choice; row = lambda: '(' + ', '.join(lit(R, c) for c in COLS) + ')'; back = C(['', '', ' returning k, s, i, d, t', ' returning *']); c = C([x for x in COLS if x != 'k'])
    return C([lambda: f'insert into {t} values {", ".join(row() for _ in range(R.randrange(1, 6)))}{back}'] * 3 + [lambda: f'update {t} set {c} = {lit(R, c)} where k % {C([2, 5, 1])} = 0{back}'] * 2 + [lambda: f'delete from {t} where k % {C([7, 11])} = {R.randrange(7)}{back}', lambda: f'delete from {t} where i = {lit(R, "i")}{back}',
        lambda: f"merge into {t} x using (select {R.randrange(99)} k, 'merged' s) y on x.k = y.k when matched then update set s = y.s when not matched then insert (k, s) values (y.k, y.s)", lambda: f'insert into {t} (k) values (\'x\'){back}', lambda: f'update {t} set i = 1 / 0 + l{back}'])()

def changes(R, srv, ways, times):
    names = [f't{j}' for j in range(len(ways))]; h = Http(srv)
    for n in names: h.run(f'create or replace table {n} (' + ', '.join(f'{c} {t}' for c, t in COLS.items()) + ')')
    look = lambda n: [tuple(map(repr, r)) for r in h.run(f'select * from {n} order by all')[0]]; ok = 0
    for _ in range(times):
        together = R.random() < .4; commit = R.random() < .6; state = R.getrandbits(40); qs = []; got = []
        for w, n in zip(ways, names):
            r = random.Random(state); out = []
            if together: w.begin()
            for _ in range(r.randrange(1, 4) if together else 1):
                q = change(r, n); g = ask(w, q); failed = isinstance(g, Failed); out.append('refused' if failed else [tuple(map(repr, x)) for x in pg_rows(g[0], h.run(f'select * from {n} limit 0')[1])] if 'returning *' in q else sorted(map(repr, g[0])) if 'returning' in q else ['done']); qs.append((type(w).__name__, q, g.args if failed else None))
                if failed and together: break
            if together: w.end(commit and out[-1] != 'refused')
            got.append(out if 'returning *' not in str(qs) else [sorted(o) if isinstance(o, list) else o for o in out])
        states = [look(n) for n in names]
        if any(g != got[0] for g in got) or any(s != states[0] for s in states): wrong('changes', qs, got, [len(s) for s in states]); return ok
        ok += 1
    h.close(); return ok

def at_once(R, srv, qs, seconds):
    """All ways at once, beside clients that give up. `qs` have their answers."""
    end = time.monotonic() + seconds; counts = {}; lock = threading.Lock(); slow = 'select a.i, repeat(\'x\', 300) t from generate_series(1, 300000000) a(i)'
    def steady(make, seed):
        r = random.Random(seed); w = make(srv)
        while time.monotonic() < end:
            q, want = r.choice(qs); g = ask(w, q)
            with lock: counts[type(w).__name__] = counts.get(type(w).__name__, 0) + 1
            got = g.args if isinstance(g, Failed) else pg_rows(g[0], want[1])
            if got != pg_rows(want[0], want[1]): wrong(f'{type(w).__name__} beside others', q, got, want[0][:3])
        w.close()
    def rude(kind, seed):
        r = random.Random(seed)
        while time.monotonic() < end:
            wait = r.random() * .15
            try:
                if kind == 'http':
                    c = http.client.HTTPConnection('127.0.0.1', srv.h, timeout=60); qid = f'rude-{seed}-{r.getrandbits(60)}'; c.request('POST', '/v1/query', slow, {'Iceblood-Query-Id': qid}); time.sleep(wait)
                    if r.random() < .5: c.getresponse().read(5000)
                    if r.random() < .5: x = http.client.HTTPConnection('127.0.0.1', srv.h, timeout=60); x.request('DELETE', f'/v1/query/{qid}'); x.getresponse().read(); x.close()
                    c.close()
                elif kind == 'pg':
                    c = psycopg.connect(f'host=127.0.0.1 port={srv.p} user=me dbname=x', autocommit=True)
                    if r.random() < .6:
                        t = threading.Timer(wait, c.cancel); t.start()
                        try: c.execute('select count(*) from generate_series(1, 4000000000) a(i) where i % 7 = 3'); wrong('a cancelled query answers')
                        except psycopg.errors.QueryCanceled: pass
                        t.join()
                        if c.execute('select 41 + 1').fetchone() != (42,): wrong('after a cancel')
                    else: c.pgconn.send_query(slow.encode()); time.sleep(wait); os.close(os.dup(c.fileno())); socket.socket(fileno=os.dup(c.fileno())).shutdown(socket.SHUT_RDWR)
                    c.close()
                else:
                    c = Flight(srv); i = c.c.get_flight_info(fl.FlightDescriptor.for_command(slow.encode())); d = c.c.do_get(i.endpoints[0].ticket)
                    if r.random() < .7: d.read_chunk()
                    time.sleep(wait); d.cancel() if r.random() < .6 else None; c.close()
                with lock: counts['rude ' + kind] = counts.get('rude ' + kind, 0) + 1
            except Exception as e:
                if 'memory' not in str(e): wrong(f'a rude client over {kind}', repr(e))
    ts = [threading.Thread(target=steady, args=(m, R.getrandbits(30)), daemon=True) for m in (Http, Http, Flight, Flight, lambda s: Pg(s, True), lambda s: Pg(s, False))] + [threading.Thread(target=rude, args=(k, R.getrandbits(30)), daemon=True) for k in ('http', 'pg', 'flight')]
    [t.start() for t in ts]; [t.join(seconds + 60) for t in ts]
    if any(t.is_alive() for t in ts): wrong('a client hangs')
    if srv.proc.poll() is not None: wrong('the server ended')
    return counts

if __name__ == '__main__':
    asked = refused = changed = 0; counts = {}
    for seed in range(SEED, SEED + N):
        R = random.Random(seed)
        with tempfile.TemporaryDirectory(prefix='three-ways-') as folder:
            srv = Served(folder, *R.choice([[], ['--queries', '2'], ['--memory', '300']]))
            try:
                h = Http(srv); h.run('create table t (' + ', '.join(f'{c} {t}' for c, t in COLS.items()) + ')')
                for _ in range(2): h.run('insert into t values ' + ', '.join('(' + ', '.join(lit(R, c) for c in COLS) + ')' for _ in range(R.choice([1, 20, 60]))))
                ways = [h, Flight(srv), Adbc(srv), Pg(srv, False), Pg(srv, True)]; known = []
                for _ in range(60):
                    q = query(R, 't'); ok = compare(ways, q); asked += ok is True; refused += ok is False
                    if ok: known.append((q, h.run(q)))
                changed += changes(R, srv, [Http(srv), Adbc(srv), Pg(srv, False), Pg(srv, True)], 12)
                for k, v in at_once(R, srv, known, 5).items(): counts[k] = counts.get(k, 0) + v
            except Exception: srv.log.seek(0); print('seed', seed, srv.log.read().decode()[-1500:]); raise
            finally: srv.proc.terminate(); srv.proc.wait()
    print(f'{SEED}: {N} rounds, {asked} queries alike, {refused} refused alike, {changed} changes alike, at once {counts}, {bad} bad'); sys.exit(bad > 0)
