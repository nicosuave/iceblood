"""Equal queries of the same moment run once, and nobody can tell but by the time: each client sees its own commits, its own query id and its own
random numbers, can cancel or leave without the others noticing, and an engine that dies takes only its own client's query. Starts its own server."""
import http.client, os, random, signal, socket, subprocess, tempfile, threading, time
import pyarrow as pa

B = os.environ['ICEBLOOD']
PORT = 8123


class Client:
    """One query on a connection of its own."""
    def __init__(self, sql, id=None, headers={}):
        self.sql, self.id, self.headers = sql, id, headers
        self.status = self.value = self.body = self.error = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.conn = http.client.HTTPConnection('127.0.0.1', PORT, timeout=120)
        self.thread.start()

    def run(self):
        self.began = time.time()
        t = time.perf_counter()
        try:
            self.conn.request('POST', '/v1/query', self.sql, {**({'Iceblood-Query-Id': self.id} if self.id else {}), **self.headers})
            r = self.conn.getresponse()
            self.status, self.got_id, self.streams, self.body = r.status, r.getheader('Iceblood-Query-Id'), r.getheader('Iceblood-Streams'), r.read()
            assert not any(k in ('Iceblood-Alike', 'Iceblood-Need', 'Iceblood-Flows') for k, _ in r.getheaders())
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as e: self.error = e
        self.took = time.perf_counter() - t

    def rows(self):
        self.thread.join()
        assert self.status == 200, (self.status, self.body, self.error)
        return pa.ipc.open_stream(self.body).read_all().to_pylist()

    def leave(self):
        self.conn.sock.shutdown(socket.SHUT_RDWR)


def one(sql, **more): return Client(sql, **more).rows()


def cancel(id):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=10)
    c.request('DELETE', f'/v1/query/{id}')
    assert c.getresponse().status == 204


def cpu(pid):
    """Seconds of CPU that the server and its engines have used."""
    total, all = 0, {}
    for p in os.listdir('/proc'):
        if not p.isdigit(): continue
        try: x = open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split()
        except OSError: continue
        all[int(p)] = (int(x[1]), int(x[11]) + int(x[12]))
    for p, (parent, used) in all.items():
        if p == pid or parent == pid: total += used
    return total / os.sysconf('SC_CLK_TCK')


def engines(pid): return [int(p) for p in os.listdir('/proc') if p.isdigit() and parent_of(p) == pid]


def parent_of(p):
    try: return int(open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split()[1])
    except OSError: return 0


server = subprocess.Popen([B, 'serve', '--no-init', '--folder', tempfile.mkdtemp(), '--allow-writes', '--queries', '2'], stderr=subprocess.DEVNULL)
try:
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', PORT), 1).close(); break
        except OSError: time.sleep(.1)
    one("create table big as select range a, range % 1000 b, hash(range) c from range(3000000)")
    one("create table n (x bigint)")
    one("create view dated as select a, now() as seen from big where a < 10")
    # About a second of work for one core or more.
    heavy = 'select x.b, count(*) k, sum(hash(x.a + y.a) % 100) s from big x join (select a from big where a < {}) y on x.b = y.a % 1000 group by all order by all'
    size = 20000
    while True:
        LONG = heavy.format(size)
        c = Client(LONG)
        want = c.rows()
        if c.took > .7: break
        size *= 2
    alone = c.took
    before = cpu(server.pid)
    one(LONG)
    work = cpu(server.pid) - before
    print(f'one takes {alone:.2f} s and {work:.2f} s of CPU')

    # Some come together, the others while it runs.
    before = cpu(server.pid)
    cs = []
    for i in range(12):
        cs.append(Client(LONG, id=f'eq{i}'))
        if i >= 6: time.sleep(alone / 20)
    for i, c in enumerate(cs):
        assert c.rows() == want and c.got_id == f'eq{i}'
    used = cpu(server.pid) - before
    print(f'12 equal ones take {max(c.took for c in cs):.2f} s and {used:.2f} s of CPU')
    assert used < 2.6 * work, 'they ran more than twice'

    # What only looks equal isn't mixed up.
    cs = [Client(f'select sum(a) + {i % 3} s from big') for i in range(12)]
    base = one('select sum(a) s from big')[0]['s']
    for i, c in enumerate(cs): assert c.rows() == [{'s': base + i % 3}]

    # Random numbers are each client's own, and the time isn't before the question.
    for sql in ('select uuid() u, count(*) k from big', 'select random() u, sum(c % 7) k from big'):
        for _ in range(3): assert len({str(c.rows()[0]['u']) for c in [Client(sql) for _ in range(8)]}) == 8
    for sql in ('select epoch(now()) t, sum(hash(c) % 7) k from big', 'select max(epoch(seen)) t, (select sum(hash(c) % 7) from big) k from dated'):
        for _ in range(3):
            cs = []
            for i in range(8):
                cs.append(Client(sql))
                time.sleep(.01)
            for c in cs: assert float(c.rows()[0]['t']) >= c.began - .001, (c.rows(), c.began)

    # Whoever asks after a commit sees it.
    done, stop, wrong, seen = [0], [False], [], [0]

    def write():
        while not stop[0]:
            one(f'insert into n values ({done[0]})')
            done[0] += 1
            time.sleep(random.random() * .1)

    def read():
        while not stop[0]:
            least = done[0]
            got = one('select (select count(*) from n) k, (select sum(hash(c) % 7) from big) s')[0]['k']
            seen[0] += 1
            if got < least: wrong.append((least, got))
            time.sleep(random.random() * .03)

    ts = [threading.Thread(target=f, daemon=True) for f in [write] + [read] * 8]
    for t in ts: t.start()
    time.sleep(8)
    stop[0] = True
    for t in ts: t.join()
    print(f'{seen[0]} reads beside {done[0]} commits')
    assert not wrong and seen[0] > 50 and done[0] > 10, wrong[:5]

    # Equal changes are all made.
    had = one('select count(*) k from n')[0]['k']
    for c in [Client('insert into n values (-1)') for _ in range(6)] + [Client('with v as (select -1 x) insert into n select * from v') for _ in range(6)]: c.rows()
    assert one('select count(*) k from n')[0]['k'] == had + 12

    # Failures are everyone's own.
    for c in [Client("select sum(cast('x' || a as int)) from big") for _ in range(6)]:
        c.thread.join()
        assert 400 <= c.status < 500, (c.status, c.body)

    # Large answers, and those in several streams, arrive whole.
    for c in [Client('select a, c from big order by a') for _ in range(5)]: assert len(c.rows()) == 3000000
    for c in [Client('select a, c from big where a < 1000000 order by a', headers={'Iceblood-Max-Streams': '4'}, id=f'wide{i}') for i in range(5)]:
        got = c.rows()
        for k in range(1, int(c.streams)):
            h = http.client.HTTPConnection('127.0.0.1', PORT, timeout=60)
            h.request('GET', f'/v1/query/{c.got_id}/{k}')
            got += pa.ipc.open_stream(h.getresponse().read()).read_all().to_pylist()
        assert len(got) == 1000000 and sorted(x['a'] for x in got) == list(range(1000000))

    # One of those that wait is cancelled, and another leaves. Then the one that runs.
    for first in ('cancel', 'leave'):
        cs = [Client(LONG, id=f'{first}0')]
        time.sleep(alone / 8)
        cs += [Client(LONG, id=f'{first}{i}') for i in range(1, 6)]
        time.sleep(alone / 8)
        t = time.perf_counter()
        cancel(f'{first}1')
        cs[1].thread.join()
        assert cs[1].status == 499 and time.perf_counter() - t < .5, (cs[1].status, time.perf_counter() - t)
        cs[2].leave()
        if first == 'cancel':
            t = time.perf_counter()
            cancel('cancel0')
            cs[0].thread.join()
            assert cs[0].status == 499 and time.perf_counter() - t < .5, (cs[0].status, time.perf_counter() - t)
        else: cs[0].leave()
        for c in cs[3:]: assert c.rows() == want
        print(f'after {first}: {max(c.took for c in cs[3:]):.2f} s')
        assert max(c.took for c in cs[3:]) < 2 * alone + .5

    # When all have left, it stops.
    cs = [Client(heavy.format(size * 50), id=f'gone{i}') for i in range(5)]
    time.sleep(1)
    for c in cs: c.leave()
    time.sleep(2.5)
    before = cpu(server.pid)
    time.sleep(1)
    assert cpu(server.pid) - before < .3, 'it runs for nobody'
    assert one('select 1 k') == [{'k': 1}]

    # Its engine dies.
    for _ in range(3):
        cs = [Client(LONG) for _ in range(8)]
        time.sleep(alone / 2)
        busiest = max(engines(server.pid), key=lambda p: int(open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split()[11]))
        os.kill(busiest, signal.SIGKILL)
        lost = 0
        for c in cs:
            c.thread.join()
            if c.status == 200: assert c.rows() == want
            else: lost += 1
        assert lost <= 1, lost
    assert one(LONG) == want
    print('all right')
finally:
    server.kill()
    server.wait()
