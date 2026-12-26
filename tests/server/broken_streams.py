"""Streams of results that are cut short: engines are killed or stopped, statements cancelled or fail late, readers pause, crawl and leave.
A set of streams that all end as whole ones has every row once, whatever arrives has right rows, the query's state says what
happened, and nothing stays behind. broken_streams.py ICEBLOOD SEED SECONDS"""
import collections, http.client, io, json, os, random, signal, socket, subprocess, sys, tempfile, threading, time
import pyarrow as pa, pyarrow.compute as pc

BIN, SEED, SECONDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
ROWS = 2_000_000
folder, temp = tempfile.mkdtemp(prefix='broken-'), tempfile.mkdtemp(prefix='broken-'); tables = f'{folder}/tables'; os.mkdir(tables)
subprocess.run([BIN, '--folder', tables, f"CREATE TABLE t AS SELECT range AS k, range * 7 + 1 AS n, 'v' || range AS s FROM range({ROWS})"], check=True, capture_output=True)
with socket.socket() as s: s.bind(('127.0.0.1', 0)); PORT = s.getsockname()[1]
server = subprocess.Popen([BIN, 'serve', '--folder', tables, '--temp', temp, '--listen', f'127.0.0.1:{PORT}', '--no-init', '--allow-writes', '--memory', '300', '--queries', '4'], stderr=open(f'{folder}/log', 'w'))
for _ in range(200):
    try: socket.create_connection(('127.0.0.1', PORT), 1).close(); break
    except OSError: time.sleep(.05)
deaths = []
seen, wrong, lock = collections.Counter(), [], threading.Lock()


def bad(what, got=''):
    with lock: wrong.append(what); print('WRONG', what, str(got)[:1500], flush=True)
def note(what):
    with lock: seen[what] += 1


def call(method, path, body=None, timeout=60, **h):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=timeout); c.request(method, path, body, {k.replace('_', '-'): v for k, v in h.items()}); return c, c.getresponse()
def engines(): return [int(x) for x in subprocess.run(['pgrep', '-P', str(server.pid)], capture_output=True, text=True).stdout.split()]
def state(id):
    a = call('GET', f'/v1/query/{id}')[1]; return json.loads(a.read()) if a.status == 200 else {'state': f'status {a.status}'}


class Stream(threading.Thread):
    """Reads a stream in its own way. `whole` says whether it ended as one that has everything does."""
    def __init__(s, r, id, k, answer=None):
        super().__init__(); s.r, s.id, s.k, s.answer = random.Random(r.random()), id, k, answer; s.got, s.whole, s.left, s.why = bytearray(), False, False, ''
    def run(s):
        try:
            if s.answer is None:
                time.sleep(s.r.choice([0, 0, .1, 1])); s.answer = call('GET', f'/v1/query/{s.id}/{s.k}')
                if s.answer[1].status != 200: s.why = f'status {s.answer[1].status} {s.answer[1].read().decode()[:200]} at {time.time() % 1000:.2f}'; return
            c, a = s.answer; how = s.r.choice(['fast', 'fast', 'crawl', 'pause', 'leave']); s.how = how; size = s.r.choice([1000, 65536, 10 ** 6]) if how != 'fast' else 10 ** 6; turn = s.r.randint(1, 30); i = 0
            while True:
                x = a.read(size); i += 1
                if not x:
                    # http.client only says so where it reads all at once.
                    s.whole = True; return
                s.got += x
                if how == 'crawl' and i < 200: time.sleep(.005)
                if how == 'pause' and i == turn: time.sleep(s.r.choice([.5, 2, 4]))
                if how == 'leave' and i == turn: s.left = True; (c.sock or a.fp.raw._sock).close() if c.sock else a.close(); return
        except (OSError, http.client.HTTPException, ValueError) as e: s.why = type(e).__name__
        finally:
            if s.answer: s.answer[1].close(); s.answer[0].close()

    def rows(s):
        """What arrived, and whether Arrow's end is there."""
        out = []
        try:
            x = pa.ipc.open_stream(io.BytesIO(bytes(s.got)))
            while True: out.append(x.read_next_batch())
        except StopIteration: return out, bytes(s.got[-8:]) == b'\xff\xff\xff\xff\0\0\0\0'
        except (pa.ArrowException, OSError, EOFError): return out, False


QUERIES = [('SELECT k, n, s FROM t', ROWS, None), ('SELECT k, n, s FROM t WHERE k % 2 = 0 UNION ALL SELECT k, n, s FROM t WHERE k % 2 = 1', ROWS, None), ('SELECT a.k, b.n, a.s FROM t a JOIN t b ON a.k = b.k', ROWS, None), ('SELECT k, n, s FROM t ORDER BY k', ROWS, None),
           ("SELECT k, n, CASE WHEN k = 1999000 THEN CAST(s AS DATE)::VARCHAR ELSE s END AS s FROM t", ROWS, 'fails'), ('SELECT k, n, s FROM t WHERE k < 150000', 150000, None), ('SELECT k, n, s FROM t WHERE k % 1000 = 0', 2000, None),
           (' UNION ALL '.join(f'SELECT k, n, s FROM t WHERE k >= {i * 20000} AND k < {(i + 1) * 20000}' for i in range(100)), ROWS, None)]


def one(r):
    sql, rows, fails = r.choice(QUERIES); id = f'q{r.getrandbits(80):x}'; tx = {}
    if r.random() < .1:
        a = call('POST', '/v1/transaction')[1]; body = json.loads(a.read())
        if a.status == 200: tx = {'Iceblood_Transaction': body['id']}; note('in transactions')
    event = r.choice(['none', 'none', 'none', 'kill', 'kill', 'cancel', 'cancel', 'stop', 'kill and cancel']) ; done = threading.Event()
    def strike():
        if done.wait(r.choice([0, .02, .05, .1, .2, .5, 1.5])): return
        note(event)
        if 'kill' in event:
            for p in r.sample(e := engines(), min(len(e), r.choice([1, 1, 9]))):
                deaths.append((p, round(time.time() % 1000, 2)))
                try: os.kill(p, signal.SIGKILL)
                except OSError: pass
        if 'cancel' in event: call('DELETE', f'/v1/query/{id}')[1].read()
        if event == 'stop':
            for p in (e := engines()):
                try: os.kill(p, signal.SIGSTOP)
                except OSError: pass
            time.sleep(r.choice([.2, 1]))
            for p in e:
                try: os.kill(p, signal.SIGCONT)
                except OSError: pass
    hit = threading.Thread(target=strike) if event != 'none' else None
    if hit: hit.start()
    try:
        try: c, a = call('POST', '/v1/query', sql, Iceblood_Query_Id=id, Iceblood_Max_Streams=str(r.choice([1, 1, 2, 4, 16])), Accept=f'application/vnd.apache.arrow.stream; codecs="{r.choice(["", "lz4", "zstd"])}"', **tx)
        except (OSError, http.client.HTTPException) as e: bad(f'no answer: {type(e).__name__} {e}', (event, sql[:60])); return
        note('queries')
        if a.status != 200:
            said = a.read().decode(); note('refused')
            if event == 'none' and not fails and a.status != 500 and '08007' not in said: bad(f'refused: {sql[:60]}', said)
            return
        n = int(a.headers['Iceblood-Streams']); early = a.headers['Iceblood-Rows'] is None; note('streamed' if early else 'at once')
        ss = [Stream(r, id, 0, (c, a))] + [Stream(r, id, k) for k in range(1, n)]; skip = n > 1 and r.random() < .1
        if skip: ss.pop()
        for s in ss: s.start()
        for s in ss:
            s.join(90)
            if s.is_alive(): bad('a stream never ends', (event, sql[:60], s.k, len(s.got), state(id))); return
    finally:
        done.set()
        if hit: hit.join()
        if tx: call('POST', '/v1/transaction/rollback', **tx)[1].read()
    keys = []; whole = not skip
    for s in ss:
        got, ended = s.rows(); note('whole streams' if s.whole and ended else 'broken streams')
        if s.whole and not ended: bad('HTTP says whole, Arrow does not', (event, sql[:60], s.k, len(s.got)))
        if ended and not s.whole and not s.left and s.why not in ('', 'ConnectionResetError', 'IncompleteRead'): note(f'only Arrow ended: {s.why}')
        whole = whole and s.whole and ended
        for b in got:
            keys.append(b.column(0))
            if not (pc.equal(b.column(1), pc.add(pc.multiply(b.column(0), 7), 1)).false_count == 0 and pc.equal(b.column(2), pc.binary_join_element_wise('v', pc.cast(b.column(0), pa.string()), '')).false_count == 0): bad('wrong rows', (event, sql[:60], s.k))
    all = pa.chunked_array(keys, pa.int64()) if keys else pa.chunked_array([[]], pa.int64())
    if len(all.unique()) != len(all): bad('rows twice', (event, sql[:60], len(all) - len(all.unique())))
    if whole and len(all) != rows: bad(f'looks whole with {len(all)} of {rows} rows', (event, sql[:60], n, state(id)))
    if whole and fails: bad('a failed query looks whole', (event, state(id)))
    note('whole' if whole else 'cut short')
    if whole or skip or any(s.left for s in ss): return
    for _ in range(80):
        now = state(id)
        if now['state'] in ('failed', 'cancelled'): break
        time.sleep(.1)
    else: bad(f'cut short, but the state is {now["state"]}', (event, sql[:60], [(s.whole, s.why, getattr(s, 'how', '')) for s in ss], now, deaths[-6:]))
    if fails and event == 'none' and not seen['kill'] and not seen['kill and cancel'] and now.get('error', {}).get('sqlstate') != '22000': bad('another reason', now)


def client(i, end):
    r = random.Random(SEED * 100 + i)
    while time.time() < end: one(r)


end = time.time() + SECONDS; ts = [threading.Thread(target=client, args=(i, end)) for i in range(4)]
for t in ts: t.start()
for t in ts: t.join()
if server.poll() is not None: bad('the server ended', server.returncode)
a = call('POST', '/v1/query', 'SELECT count(*) AS n FROM t')[1]
if a.status != 200 or pa.ipc.open_stream(a).read_all()['n'].to_pylist() != [ROWS]: bad('afterwards', a.status)
for _ in range(100):
    left = [f for _, _, fs in os.walk(temp) for f in fs]
    if not left: break
    time.sleep(.7)
else: bad('files left', left[:5])
def ticks(): return sum(sum(map(int, open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split()[11:13])) for p in [server.pid] + engines())
a = ticks(); time.sleep(1)
if ticks() - a > 20: bad('the server works on', ticks() - a)
server.terminate(); server.wait(20); print(dict(seen), f'{len(wrong)} wrong'); sys.exit(bool(wrong))
