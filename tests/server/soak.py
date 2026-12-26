"""Hours of mixed load on `iceblood serve`, watching for anything that grows.

    ICEBLOOD=PATH soak.py [--seconds 7200] [--window 60] [--init FILE --schema CATALOG.SCHEMA]
            [--cache-mb 500] [--memory-mb 3000] [--options "SERVE OPTIONS"] [--rest 75] [--csv FILE] [--calm]

Four clients send short queries, over new connections or old ones. Beside them others run large groupings and joins, read a result of
6 million rows at full speed, slowly, or only its beginning, cancel queries, call tools over MCP, and write: inserts, updates, deletes and
transactions, with compaction and expired snapshots now and then so that the tables don't grow. Every 20 s or so an engine is killed, never
the oldest one. Every answer is compared with the known one, and `--calm` leaves the kills out.

Each window prints how many short queries were answered and their latencies, private memory, threads and descriptors of the front process,
private memory and age of the oldest engine, the memory of all engines, the bytes in /dev/shm and those of temporary files. At the end the
medians of the second quarter of the windows and of the last one are compared, the cache may take no more than it and the queries may in all, and after a rest nothing may be left over: no temporary files,
no more descriptors or threads than after the first rest.

Its tables are in a directory of its own, or with `--init` and `--schema` in a catalog, which is what makes engines share a cache.
Linux only, needs pyarrow. Exits with 1 if an answer is wrong or something has grown."""
import argparse, collections, csv, http.client, itertools, json, os, random, shlex, signal, socket, statistics, subprocess, sys, tempfile, threading, time
import pyarrow as pa

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--seconds', type=float, default=7200)
ap.add_argument('--window', type=float, default=60)
ap.add_argument('--init')
ap.add_argument('--schema', default='')
ap.add_argument('--cache-mb', type=int, default=500)
ap.add_argument('--memory-mb', type=int, default=3000)
ap.add_argument('--options', default='')
ap.add_argument('--rest', type=float, default=75)
ap.add_argument('--csv')
ap.add_argument('--calm', action='store_true')
a = ap.parse_args()
S = a.schema + '.' if a.schema else ''
ROWS, BROKEN, META = 6_000_000, (OSError, http.client.HTTPException), 'io.modelcontextprotocol/'
over, lock = threading.Event(), threading.Lock()
short, tally, bad, known, numbers = [], collections.Counter(), [], {}, [itertools.count(1), itertools.count(1)]

with socket.socket() as s:
    s.bind(('127.0.0.1', 0))
    PORT = s.getsockname()[1]
tmp = tempfile.TemporaryDirectory()
TEMP = tmp.name + '/temp'
os.makedirs(TEMP)
os.makedirs(tmp.name + '/lake')
where = ['--init', a.init] if a.init else ['--no-init', '--folder', tmp.name + '/lake']
log = open(tmp.name + '/log', 'w')
p = subprocess.Popen([os.environ['ICEBLOOD'], 'serve', '--listen', f'127.0.0.1:{PORT}', *where, '--temp', TEMP, '--allow-writes', '--cache-memory', str(a.cache_mb), '--total-memory', str(a.memory_mb), *shlex.split(a.options)], stdout=log, stderr=log)


def wrong(what):
    with lock: bad.append(what)
    if len(bad) < 30: print('WRONG', what, flush=True)


def link(): return http.client.HTTPConnection('127.0.0.1', PORT, timeout=300)


def ask(c, method, path, body=None, **headers):
    c.request(method, path, body, headers)
    r = c.getresponse()
    return r.status, r.read()


def once(method, path, body=None, **headers):
    """An answer over a connection of its own. Status 0 is one that broke, as those of killed engines do."""
    c = link()
    try: return ask(c, method, path, body, **headers)
    except BROKEN: return 0, b''
    finally: c.close()


def sql(text, **headers): return once('POST', '/v1/query', text.encode(), **headers)
def rows(data): return [tuple(r.values()) for r in pa.ipc.open_stream(data).read_all().to_pylist()]


def sure(text):
    status, data = sql(text)
    assert status == 200, (text, status, data)
    return rows(data)


def judge(kind, status, data, right=None):
    """Counts an answer, and compares it if it is one. A killed engine's queries fail, and so do writes that lost to others."""
    if status == 200:
        if right is not None and rows(data) != right: wrong(f'{kind}: {rows(data)[:3]} instead of {right[:3]}')
        tally[kind] += 1
        return True
    what = json.loads(data)['error'] if status else {'sqlstate': 'broken', 'message': ''}
    tally[f'{kind} {what["sqlstate"]}'] += 1
    if what['sqlstate'] not in ('broken', 'XX000', '57014', '40001', '08007', '25P03', '25P02', '25P01') or what['sqlstate'] == 'XX000' and 'crashed' not in what['message']: wrong(f'{kind}: {status} {what}')
    return False


# ---- Clients ----

def brief(me, rnd):
    c = link()
    while not over.is_set():
        if rnd.random() < .1:
            c.close()
            c = link()
        k = rnd.randrange(ROWS - 1000)
        text, right = rnd.choice([(f'select count(*), sum(k) from {S}big where k between {k} and {k + 99}', [(100, 100 * k + 4950)]), (f'select name from {S}small where id = {k % 1000}', [(f'name {k % 1000}',)]),
                                  (f'select count(*) from (select b from {S}t group by b having count(*) <> 3 or sum(n) <> 6)', [(0,)])])
        t = time.monotonic()
        try: status, data = ask(c, 'POST', '/v1/query', text.encode())
        except BROKEN:
            status, data = 0, b''
            c.close()
            c = link()
        if judge('short', status, data, right):
            with lock: short.append(time.monotonic() - t)
        time.sleep(rnd.uniform(0, .02))
    c.close()


HEAVY = ['select count(*), sum(n) from (select k % 3000000 as g, count(*) as n from {S}big group by g)', 'select count(*), sum(x.v) from {S}big x join {S}big y on x.k = y.k + 1',
         'select max(r), sum(v) from (select v, row_number() over (order by v, k) as r from {S}big)']


def heavy(me, rnd):
    while not over.is_set():
        i = rnd.randrange(len(HEAVY))
        judge('heavy', *sql(HEAVY[i].format(S=S)), known[i])


def bulky(me, rnd):
    while not over.is_set():
        way, id, c = rnd.choice(['all', 'slow', 'leave', 'cancel']), f'b{rnd.getrandbits(60)}', link()
        try:
            c.request('POST', '/v1/query', f'select k, v, name from {S}big'.encode(), {'Iceblood-Query-Id': id})
            r = c.getresponse()
            if r.status != 200:
                judge(way, r.status, r.read())
                continue
            got, n = 0, 0
            # The rows are counted without holding them.
            for batch in pa.ipc.open_stream(r):
                n += batch.num_rows
                got += 1
                if way == 'slow' and got < 200: time.sleep(.05)
                if way == 'leave' and got == 5: break
                if way == 'cancel' and got == 5: once('DELETE', f'/v1/query/{id}')
            if way in ('all', 'slow') and n != ROWS: wrong(f'{way}: {n} rows')
            tally[way] += 1
        # An early end shows as a broken connection, which pyarrow passes on or calls an invalid stream.
        except (*BROKEN, pa.ArrowInvalid): tally[way + ' broken'] += 1
        finally: c.close()


def canceller(me, rnd):
    while not over.is_set():
        id = f'c{rnd.getrandbits(60)}'
        stop = threading.Timer(rnd.uniform(0, .5), once, ('DELETE', f'/v1/query/{id}'))
        stop.start()
        judge('cancelled', *sql(rnd.choice(HEAVY).format(S=S), **{'Iceblood-Query-Id': id}))
        stop.join()


def agent(me, rnd):
    n = 0
    while not over.is_set():
        n += 1
        k = rnd.randrange(1000)
        name, given = rnd.choice([('query', {'sql': f'select name from {S}small where id = {k}'}), ('describe_table', {'table': f'{S}small'}), ('query', {'sql': HEAVY[0].format(S=S)})])
        call = {'jsonrpc': '2.0', 'id': n, 'method': 'tools/call', 'params': {'name': name, 'arguments': given, '_meta': {META + 'protocolVersion': '2026-07-28', META + 'clientCapabilities': {}}}}
        status, data = once('POST', '/mcp', json.dumps(call).encode(), **{'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream', 'MCP-Protocol-Version': '2026-07-28', 'Mcp-Method': 'tools/call', 'Mcp-Name': name})
        if status != 200 or b'"error"' in data: wrong(f'{name} over MCP: {status} {data[:300]}')
        failed = b'"isError":true' in data
        if failed and b'crashed' not in data: wrong(f'{name} over MCP: {data[:300]}')
        elif not failed and 'id =' in given.get('sql', '') and f'name {k}'.encode() not in data: wrong(f'{name} over MCP: {data[:300]}')
        tally['tools' + (' failed' if failed else '')] += 1
        time.sleep(rnd.uniform(0, .2))


def writer(me, rnd):
    while not over.is_set():
        n = next(numbers[me])
        b = (me + 1) * 1_000_000_000 + n
        add = f'insert into {S}t values ({b}, 1), ({b}, 2), ({b}, 3)'
        if n % 40 == 0 and me == 0:
            for call in [f'delete from {S}t where b % 1000000000 < {n - 200}', f"call system.rewrite_data_files('{S}t')", f"call system.expire_snapshots(table => '{S}t', retain_last => 5)"]: judge('upkeep', *sql(call))
        elif rnd.random() < .5: judge('insert', *sql(add))
        else:
            status, data = once('POST', '/v1/transaction')
            if not judge('begin', status, data): continue
            turn = {'Iceblood-Transaction': json.loads(data)['id']}
            fine = all([judge('in a transaction', *sql(x, **turn)) for x in [add, f'update {S}t set n = 4 - n where b = {b}']])
            if not judge('commit', *once('POST', '/v1/transaction/' + ('commit' if fine and rnd.random() < .8 else 'rollback'), b'', **turn)): tally['transactions lost'] += 1
        time.sleep(rnd.uniform(0, .5))


def killer(me, rnd):
    while not over.wait(rnd.uniform(10, 30)):
        es = engines()[1:]
        if es:
            try: os.kill(rnd.choice(es), signal.SIGKILL)
            except ProcessLookupError: continue
            tally['engines killed'] += 1


# ---- Watching ----

def engines():
    """The living engines, the oldest first."""
    out = []
    for x in subprocess.run(['pgrep', '-P', str(p.pid)], capture_output=True, text=True).stdout.split():
        try: f = open(f'/proc/{x}/stat').read().rsplit(')', 1)[1].split()
        except OSError: continue
        if f[0] != 'Z': out.append((int(f[19]), int(x)))
    return [x for _, x in sorted(out)]


def private(x):
    try: return sum(int(l.split()[1]) for l in open(f'/proc/{x}/smaps_rollup') if l.startswith('Pss_Anon:')) / 1000
    except OSError: return 0


def temporary():
    size = 0
    for d, _, fs in os.walk(TEMP):
        for f in fs:
            try: size += os.lstat(f'{d}/{f}').st_blocks * 512
            except OSError: pass
    return size / 1e6


def shared():
    s = os.statvfs('/dev/shm')
    return (s.f_blocks - s.f_bfree) * s.f_frsize / 1e6


def look():
    es = engines()
    return {'front MB': private(p.pid), 'threads': len(os.listdir(f'/proc/{p.pid}/task')), 'fds': len(os.listdir(f'/proc/{p.pid}/fd')), 'engines': len(es), 'oldest': es[0] if es else 0, 'oldest MB': private(es[0]) if es else 0,
            'oldest fds': len(os.listdir(f'/proc/{es[0]}/fd')) if es else 0, 'engines MB': sum(map(private, es)), 'shm MB': shared(), 'temp MB': temporary()}


def median(windows, name): return statistics.median(w[name] for w in windows)


def rest():
    """What stays once nobody has asked for anything for longer than spare engines live."""
    time.sleep(a.rest)
    return look()


def told(w): return ' '.join(f'{k} {v:.0f}' if isinstance(v, float) else f'{k} {v}' for k, v in w.items())


def load(seconds):
    """The windows of so many seconds of load."""
    over.clear()
    crew = [(brief, 4), (heavy, 1), (bulky, 2), (canceller, 1), (agent, 1), (writer, 2), (killer, 0 if a.calm else 1)]
    crew = [threading.Thread(target=f, args=(k, random.Random(f'{f.__name__} {k}'))) for f, n in crew for k in range(n)]
    for t in crew: t.start()
    out, begun = [], time.monotonic()
    while time.monotonic() - begun < seconds and p.poll() is None:
        looks = []
        end = time.monotonic() + a.window
        while time.monotonic() < end:
            time.sleep(min(2, max(end - time.monotonic(), 0)))
            looks.append(look())
        with lock:
            took = sorted(short)
            short.clear()
        if not took:
            wrong('no short query was answered for a whole window')
            took = [0]
        w = {'minute': round((time.monotonic() - begun) / 60, 1), 'short': len(took), 'p50 ms': took[len(took) // 2] * 1000, 'p99 ms': took[int(len(took) * .99)] * 1000}
        w |= {k: statistics.median(l[k] for l in looks) if k != 'oldest' else looks[-1][k] for k in looks[0]}
        out.append(w)
        print(told(w), flush=True)
    over.set()
    for t in crew: t.join(320)
    if any(t.is_alive() for t in crew): wrong('a request is never answered')
    return out


try:
    for _ in range(100):
        if once('GET', '/v1/server')[0] == 200: break
        time.sleep(.1)
    if S: sql(f'create schema if not exists {a.schema}')
    for x in ['big', 'small', 't']: sql(f'drop table if exists {S}{x}')
    for x in [f"create table {S}big as select r::bigint as k, (r * 7919 % 1000)::integer as v, 'name ' || (r % 5000) as name from range({ROWS}) x(r)", f"create table {S}small as select r::integer as id, 'name ' || r as name from range(1000) x(r)",
              f"create table {S}t (b bigint, n bigint) with ('history.expire.max-snapshot-age-ms' = '1000')"]: sure(x)
    known.update({i: sure(q.format(S=S)) for i, q in enumerate(HEAVY)})
    assert known[0] == [(3000000, ROWS)], known
    load(min(a.window, a.seconds / 4))
    first = rest()
    print('at rest:', told(first), flush=True)
    windows = load(a.seconds)
    if p.poll() is not None: sys.exit(f'the server ended with {p.returncode}: {open(log.name).read()[-2000:]}')
    if sure(f'select count(*) from (select b from {S}t group by b having count(*) <> 3 or sum(n) <> 6)') != [(0,)]: wrong('batches are not whole')
    last = rest()
    print('at rest:', told(last))
finally:
    over.set()
    p.terminate()
    p.wait(20)
if a.csv:
    with open(a.csv, 'w', newline='') as f:
        out = csv.DictWriter(f, windows[0])
        out.writeheader()
        out.writerows(windows)
print(', '.join(f'{k} {n}' for k, n in sorted(tally.items())))
q = len(windows) // 4
if q:
    # Growth beyond noise. What the oldest engine holds follows its last queries, and counts only if it is the same one.
    before, after = windows[q:2 * q], windows[-q:]
    for name, times, more in [('p50 ms', 1.3, 5), ('p99 ms', 1.5, 50), ('front MB', 1.1, 20), ('threads', 1.1, 10), ('fds', 1.1, 20), ('oldest MB', 1.3, 200), ('oldest fds', 1.1, 20), ('temp MB', 1.5, 500)]:
        x, y = median(before, name), median(after, name)
        print(f'{name}: {x:.1f} then {y:.1f}')
        if name.startswith('oldest') and before[0]['oldest'] != after[-1]['oldest']: print('  another engine')
        elif y > x * times + more: wrong(f'{name} grew from {x:.1f} to {y:.1f}')
# The shared cache keeps what was read, files that are gone by now too, until its room is used up.
if (most := max(w['shm MB'] for w in windows)) > (a.cache_mb + a.memory_mb) * 1.05: wrong(f'/dev/shm had {most:.0f} MB')
# The front keeps the buffers it freed in glibc's arenas: 72 MB more after 2 hours, level from the first hour on.
for name, more in [('front MB', 100), ('threads', 8), ('fds', 8), ('temp MB', 0)]:
    if last[name] > first[name] + more: wrong(f'at rest, {name} was {first[name]:.1f} and is {last[name]:.1f}')
sys.exit(bool(bad))
