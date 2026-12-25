"""Clients of every kind beside engines that are killed or stopped, for a while and then checked.

    ICEBLOOD=PATH chaos.py [SEED [SECONDS]]

Writers insert batches of three rows, and in transactions move money between accounts and note that they did. Readers ask for answers that are known, some slowly,
some leave or cancel. Vandals send damaged requests. Meanwhile engines get SIGKILL, or SIGSTOP with or without SIGCONT.

Every answer that is whole has to be right, and nobody may see half a batch or half a transaction. What a write says of itself has to be true
in the end: made, not made, or unknown. The server answers `GET /v1/server` within 2 s throughout. At the end it has no more descriptors than
before, and once it is gone there are no processes and no temporary files left. Starts its own server. Linux only."""
import collections, http.client, json, os, random, signal, socket, subprocess, sys, tempfile, threading, time
import pyarrow as pa

SEED, SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 1, float(sys.argv[2]) if len(sys.argv) > 2 else 45
BIG, HUGE = 'select count(*), sum(k), max(v) from big', 'select k, v from big'
bad, seen, left_open, tally = [], {}, [], collections.Counter()
over = threading.Event()

with socket.socket() as s:
    s.bind(('127.0.0.1', 0))
    PORT = s.getsockname()[1]
tmp = tempfile.TemporaryDirectory()
os.makedirs(tmp.name + '/lake')
os.makedirs(tmp.name + '/temp')
p = subprocess.Popen([os.environ['ICEBLOOD'], 'serve', '--listen', f'127.0.0.1:{PORT}', '--folder', tmp.name + '/lake', '--temp', tmp.name + '/temp', '--allow-writes', '--transactions', '16', '--no-init'], stdout=subprocess.DEVNULL)


def wrong(what):
    bad.append(what)
    if len(bad) < 30: print('WRONG', what, flush=True)


def ask(method, path, body=None, turn=None, timeout=60, **headers):
    """Status, body and headers. Status 0 is a connection that broke."""
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=timeout)
    if turn: headers['Iceblood-Transaction'] = turn
    try:
        c.request(method, path, body, headers)
        r = c.getresponse()
        return r.status, r.read(), r.headers
    except TimeoutError: return -1, b'', {}
    except (OSError, http.client.HTTPException): return 0, b'', {}
    finally: c.close()


def rows(data): return [tuple(r.values()) for r in pa.ipc.open_stream(data).read_all().to_pylist()]


def state(status, data):
    """What an answer says: ok, unknown, or the state of its error."""
    if status == 200: return 'ok'
    if status <= 0: return 'unknown'
    e = json.loads(data)['error']
    if 'after it had made its change' in e['message']: return 'ok'
    return 'unknown' if e['sqlstate'] == '08007' or 'may have' in e['message'] or 'may or may not' in e['message'] else e['sqlstate']


def sql(text, turn=None, **headers): return ask('POST', '/v1/query', text.encode(), turn, **headers)


def sure(text):
    status, data, _ = sql(text)
    assert status == 200, (text, status, data)
    return rows(data)


def engines():
    out = {}
    for x in subprocess.run(['pgrep', '-P', str(p.pid)], capture_output=True, text=True).stdout.split():
        try: out[int(x)] = open(f'/proc/{x}/stat').read().rsplit(')', 1)[1].split()[0]
        except OSError: pass
    return {x for x, s in out.items() if s != 'Z'}


def descriptors():
    """How many of each kind the server has."""
    out = collections.Counter()
    for f in os.listdir(f'/proc/{p.pid}/fd'):
        try: out[os.readlink(f'/proc/{p.pid}/fd/{f}').split(':')[0].replace(tmp.name, '')] += 1
        except OSError: pass
    return out


def writer(me, rnd):
    n = 0
    while not over.is_set():
        n += 1
        batch = (me + 1) * 1_000_000 + n
        if rnd.random() < .5:
            id = f'w{batch}'
            stop = threading.Timer(rnd.uniform(0, .05), ask, ('DELETE', f'/v1/query/{id}'))
            if rnd.random() < .3: stop.start()
            status, data, _ = sql(f'insert into t values ({batch}, 1), ({batch}, 2), ({batch}, 3)', **{'Iceblood-Query-Id': id})
            stop.cancel()
            seen[batch] = state(status, data)
            tally['insert ' + seen[batch]] += 1
            continue
        status, data, _ = ask('POST', '/v1/transaction')
        if status != 200:
            tally[f'begin {state(status, data)}'] += 1
            time.sleep(.05)
            continue
        turn, amount, end = json.loads(data)['id'], rnd.randint(1, 9), rnd.choice(['commit'] * 12 + ['rollback'] * 3 + ['leave'])
        fine = all(sql(x, turn)[0] == 200 for x in [f'insert into a values ({batch}, 0)', f'update a set m = m - {amount} where k = {me}', f'update a set m = m + {amount} where k = {me} + 4'])
        if end == 'leave':
            left_open.append(turn)
            continue
        if not fine: end = 'rollback'
        status, data, _ = ask('POST', f'/v1/transaction/{end}', b'', turn)
        seen[batch] = state(status, data) if end == 'commit' else 'rolled back'
        tally[f'{end} {state(status, data)}'] += 1


def reader(me, rnd):
    while not over.is_set():
        way = rnd.choice(['sum', 'sum', 'batches', 'money', 'all', 'all', 'slow', 'cancel', 'leave'])
        if way in ('sum', 'batches', 'money'):
            text = {'sum': BIG, 'batches': 'select count(*) from (select b from t group by b having count(*) <> 3 or sum(n) <> 6)', 'money': 'select sum(m) from a'}[way]
            status, data, _ = sql(text)
            if status == 200 and rows(data) != {'sum': known, 'batches': [(0,)], 'money': [(0,)]}[way]: wrong(f'{text}: {rows(data)}')
            tally[f'{way} {state(status, data)}'] += 1
            continue
        id = f'q{me}-{rnd.getrandbits(60)}'
        c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=60)
        try:
            c.request('POST', '/v1/query', HUGE.encode(), {'Iceblood-Query-Id': id, 'Iceblood-Max-Streams': '3'})
            if way == 'leave': continue
            r = c.getresponse()
            if way == 'cancel': ask('DELETE', f'/v1/query/{id}')
            got = []
            while x := r.read(1 << 20):
                got.append(x)
                if way == 'slow': time.sleep(.1)
            if r.status != 200:
                tally[f'{way} {state(r.status, b"".join(got))}'] += 1
                continue
            n = pa.ipc.open_stream(b''.join(got)).read_all().num_rows
            for k in range(1, int(r.headers['Iceblood-Streams'])):
                status, data, _ = ask('GET', f'/v1/query/{id}/{k}')
                if status != 200: raise http.client.IncompleteRead(b'')
                n += pa.ipc.open_stream(data).read_all().num_rows
            if n != known[0][0]: wrong(f'{way}: {n} rows of {HUGE}')
            tally[way + ' ok'] += 1
        except (OSError, http.client.HTTPException): tally[way + ' broken'] += 1
        # A stream that ends early mustn't look whole.
        except pa.ArrowInvalid as e: wrong(f'{way}: a whole answer that is damaged: {e}')
        finally: c.close()


def vandal(me, rnd):
    good = [b'POST /v1/query HTTP/1.1\r\nHost: localhost\r\nContent-Length: 8\r\n\r\nselect 1', b'POST /v1/query HTTP/1.1\r\nHost: localhost\r\nIceblood-Sql-Length: 9\r\nContent-Length: 40\r\n\r\nselect $1' + b'\xff' * 31,
            b'GET /v1/query/x/1 HTTP/1.1\r\nHost: localhost\r\n\r\n', b'POST /v1/transaction/commit HTTP/1.1\r\nHost: localhost\r\nIceblood-Transaction: x\r\nContent-Length: 0\r\n\r\n', b'POST /v1/schema HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nselec\r\n0\r\n\r\n']
    held = []
    while not over.is_set():
        b = bytearray(rnd.choice(good))
        for _ in range(rnd.randint(0, 3)): b[rnd.randrange(len(b))] = rnd.choice([0, 10, 13, 32, 58, 255, rnd.randrange(256)])
        b = b[:rnd.randrange(1, len(b) + 1)] if rnd.random() < .4 else b * rnd.choice([1, 1, 2, 50])
        try:
            s = socket.create_connection(('127.0.0.1', PORT), timeout=2)
            s.sendall(b)
            if rnd.random() < .3: held.append(s)
            else:
                s.settimeout(.2)
                try: s.recv(1000)
                finally: s.close()
        except OSError: pass
        tally['damaged requests'] += 1
        if len(held) > 100: held.pop(rnd.randrange(len(held))).close()
        time.sleep(.01)
    for s in held: s.close()


def killer(me, rnd):
    while not over.is_set():
        time.sleep(rnd.uniform(.1, 1.5))
        es = sorted(engines())
        if not es: continue
        x, how = rnd.choice(es), rnd.choice(['kill', 'kill', 'pause', 'stop'])
        try:
            os.kill(x, signal.SIGKILL if how == 'kill' else signal.SIGSTOP)
            tally['engines: ' + how] += 1
            if how == 'pause':
                time.sleep(rnd.uniform(.05, 2))
                os.kill(x, signal.SIGCONT)
        except ProcessLookupError: pass


def prober(me, rnd):
    while not over.is_set():
        t = time.time()
        status = ask('GET', '/v1/server', timeout=20)[0]
        if status != 200 or time.time() - t > 2: wrong(f'GET /v1/server: {status} after {time.time() - t:.1f} s')
        tally['probes'] += 1
        time.sleep(.1)


try:
    for _ in range(100):
        if ask('GET', '/v1/server')[0] == 200: break
        time.sleep(.1)
    for x in ['create table big as select r::bigint as k, r % 1000 as v from range(300000) x(r)', 'create table t (b bigint, n bigint)', 'create table a as select r::bigint as k, 0::bigint as m from range(8) x(r)']: sure(x)
    known = sure(BIG)
    assert known == [(300000, 44999850000, 999)]
    first = descriptors()
    crew = [threading.Thread(target=f, args=(k, random.Random(f'{SEED} {f.__name__} {k}'))) for f, n in [(writer, 4), (reader, 4), (vandal, 2), (killer, 1), (prober, 1)] for k in range(n)]
    for t in crew: t.start()
    time.sleep(SECONDS)
    over.set()
    for t in crew: t.join(90)
    if any(t.is_alive() for t in crew): wrong('a request is never answered')
    if p.poll() is not None: sys.exit(f'the server ended with {p.returncode}')
    # An engine that was stopped while nobody waited for it is found out by the next query.
    for x in engines(): os.kill(x, signal.SIGCONT)
    for x in left_open: ask('POST', '/v1/transaction/rollback', b'', x)
    made = {b for b, in sure('select b from t union select k from a')}
    for b, how in seen.items():
        if how == 'ok' and b not in made: wrong(f'batch {b} is lost')
        if how not in ('ok', 'unknown') and b in made: wrong(f'batch {b} is there, but its writer was told {how}')
    if n := sure('select count(*) from (select b from t group by b having count(*) <> 3 or sum(n) <> 6)')[0][0]: wrong(f'{n} batches are not whole')
    if sure('select sum(m) from a') != [(0,)]: wrong('half of a transaction was made')
    if sure(BIG) != known: wrong('another answer at the end')
    # Engines that aren't needed end after a minute without work, and a dead one is found by the next query. Each that stays has a few.
    for _ in range(90):
        now = descriptors()
        if now.total() <= first.total() + 20 + 6 * len(engines()): break
        time.sleep(1)
        sure('select 1')
    else: wrong(f'{now.total()} descriptors, {first.total()} at first, more of {(now - first).most_common(4)}')
    left = engines()
finally: p.terminate()
p.wait(20)
for _ in range(50):
    alive = [x for x in left if os.path.exists(f'/proc/{x}') and 'engine' in open(f'/proc/{x}/cmdline').read()]
    rest = [f for _, ds, fs in os.walk(tmp.name + '/temp') for f in ds + fs]
    if not alive and not rest: break
    time.sleep(.1)
if alive: wrong(f'engines outlive the server: {alive}')
if rest: wrong(f'temporary files are left: {rest[:5]}')
print(f'seed {SEED}:', ', '.join(f'{k} {n}' for k, n in sorted(tally.items())))
sys.exit(bool(bad))
