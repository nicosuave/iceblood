"""Queries wait for their turn first come, first served, for as long as their clients do or the options say, and hold no worker meanwhile.
What waits for something else leaves workers for the rest, and is bounded. Starts its own servers, most with one place."""
import collections, http.client, json, os, socket, subprocess, tempfile, threading, time

B = os.environ['ICEBLOOD']
LONG = b'select count(*) from range(3000000) a, range(3000000) b where a.range * b.range % 7 = 3'


def ask(method, path, body=None, timeout=60, **headers):
    c = http.client.HTTPConnection('127.0.0.1', 8123, timeout=timeout)
    c.request(method, path, body, headers)
    r = c.getresponse()
    return r.status, r.read()


def quick(what):
    """The server still answers what needs no engine."""
    t = time.perf_counter()
    assert ask('GET', '/v1/server', timeout=20)[0] == 200
    took = time.perf_counter() - t
    print(f'{what}: answered in {took * 1000:.0f} ms')
    assert took < 1, what


def crowd(n, *what, **headers):
    got = []

    def one():
        try: got.append(ask(*what, **headers)[0])
        except OSError: pass
    ts = [threading.Thread(target=one, daemon=True) for _ in range(n)]
    for t in ts: t.start()
    return ts, got


def begin(id):
    """Starts a query that runs until it is cancelled."""
    ts, got = crowd(1, 'POST', '/v1/query', LONG, **{'Iceblood-Query-Id': id})
    time.sleep(1)
    return ts[0], got


def state(id): return json.loads(ask('GET', f'/v1/query/{id}')[1]).get('state')


def serve(*options):
    p = subprocess.Popen([B, 'serve', '--folder', tempfile.mkdtemp(), *options], stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', 8123), 1).close(); break
        except OSError: time.sleep(.1)
    return p


p = serve('--queries', '1', '--trials', '0')
try:
    for id, path, body, n in (('a', '/v1/query', b'select 1', 1500), ('b', '/v1/schema', b'select 1', 300), ('c', '/v1/tables?namespace=x', None, 300)):
        first, _ = begin(id)
        ts, got = crowd(n, 'POST' if body else 'GET', path, body)
        time.sleep(1)
        quick(f'{n} waiting for {path}')
        assert got == [], (path, got)
        assert ask('DELETE', f'/v1/query/{id}')[0] == 204
        for t in [first, *ts]: t.join(60)
        print(path, dict(collections.Counter(got)))
        assert len(got) == n and len(set(got)) == 1 and 503 not in got, got

    # Other streams of a query that isn't done are waited for in workers, so only 64 can.
    first, _ = begin('d')
    ts, got = crowd(100, 'GET', '/v1/query/d/1')
    time.sleep(1)
    quick('100 waiting for a stream')
    assert collections.Counter(got) == {503: 36}, got
    ask('DELETE', '/v1/query/d')
    for t in [first, *ts]: t.join(60)
    assert collections.Counter(got) == {503: 36, 499: 64}, got

    # Turns come in the order of arrival, also to what a client sends behind another request.
    first, _ = begin('e')
    order, lines = [], []
    for i in range(40):
        def one(i=i):
            assert ask('POST', '/v1/query', b'select count(*) from range(3000000) where range %% 7 = 3 and range <> %d' % i, **{'Iceblood-Query-Id': f'o{i}'})[0] == 200
            order.append(i)
        lines.append(threading.Thread(target=one, daemon=True))
        lines[-1].start()
        time.sleep(.02)
    double = socket.create_connection(('127.0.0.1', 8123), 60)
    one = b'POST /v1/query HTTP/1.1\r\nContent-Length: 8\r\n\r\nselect 1'
    double.sendall(one)
    time.sleep(.2)
    double.sendall(one)

    # Of those that wait, one is cancelled and one's client leaves. Both end at once, and the others keep their places.
    waits, told = crowd(1, 'POST', '/v1/query', b'select 1', **{'Iceblood-Query-Id': 'cancelled'})
    left = http.client.HTTPConnection('127.0.0.1', 8123)
    left.request('POST', '/v1/query', b'select 1', {'Iceblood-Query-Id': 'left'})
    time.sleep(.3)
    assert state('cancelled') == state('left') == 'running'
    assert ask('DELETE', '/v1/query/cancelled')[0] == 204
    left.close()
    waits[0].join(5)
    time.sleep(.3)
    assert told == [499] and state('left') == 'cancelled' and order == [], (told, state('left'), order)
    ask('DELETE', '/v1/query/e')
    for t in lines: t.join(60)
    assert len(order) == 40 and max(abs(a - i) for i, a in enumerate(order)) <= 1, order
    heard = b''
    while heard.count(b'HTTP/1.1 200') < 2 or not heard.endswith(b'0\r\n\r\n'): heard += double.recv(65536)
    double.close()
    # Nobody has kept the turn.
    assert ask('POST', '/v1/query', b'select 1', timeout=5)[0] == 200
    print('in order')
finally:
    p.kill()
    p.wait()

p = serve('--queries', '1', '--trials', '0', '--max-waiting', '10', '--wait-timeout', '3')
try:
    first, _ = begin('a')
    ts, got = crowd(100, 'POST', '/v1/query', b'select 1')
    time.sleep(1)
    assert collections.Counter(got) == {503: 90}, got
    for t in ts: t.join(10)
    assert collections.Counter(got) == {503: 100} and state('a') == 'running', got
    ask('DELETE', '/v1/query/a')
    first.join(10)
    assert ask('POST', '/v1/query', b'select 1', timeout=5)[0] == 200
    print('limits')
finally:
    p.kill()
    p.wait()

# Those that wait to begin a transaction don't keep the open one from ending, which is what they wait for.
p = serve('--queries', '2', '--allow-writes', '--transactions', '1')
try:
    status, body = ask('POST', '/v1/transaction')
    assert status == 200, body
    mine = {'Iceblood-Transaction': json.loads(body)['id']}
    ts, got = crowd(100, 'POST', '/v1/transaction')
    time.sleep(1)
    quick('100 waiting for a transaction')
    assert collections.Counter(got) == {503: 36}, got
    t = time.perf_counter()
    assert ask('POST', '/v1/query', b'select 1', **mine)[0] == 200
    assert ask('POST', '/v1/query', b'select 1')[0] == 200
    assert ask('POST', '/v1/transaction/commit', **mine)[0] == 200
    assert time.perf_counter() - t < 3
    for t in ts: t.join(60)
    assert collections.Counter(got) == {503: 99, 200: 1}, got
finally:
    p.kill()
    p.wait()
print('ok')
