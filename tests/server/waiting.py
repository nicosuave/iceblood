"""Requests that wait for a query to end leave workers for the rest, and are bounded. Starts its own server, with one place."""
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
    ts = [threading.Thread(target=lambda: got.append(ask(*what, **headers)[0]), daemon=True) for _ in range(n)]
    for t in ts: t.start()
    return ts, got


def serve(*options):
    p = subprocess.Popen([B, 'serve', '--folder', tempfile.mkdtemp(), *options], stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', 8123), 1).close(); break
        except OSError: time.sleep(.1)
    return p


p = serve('--queries', '1')
try:
    for id, path, body in (('a', '/v1/query', b'select 1'), ('b', '/v1/schema', b'select 1'), ('c', '/v1/query/c/1', None)):
        first = threading.Thread(target=ask, args=('POST', '/v1/query', LONG), kwargs={'Iceblood-Query-Id': id}, daemon=True)
        first.start()
        time.sleep(1)
        ts, got = crowd(100, 'POST' if body else 'GET', path, body)
        time.sleep(1)
        quick(f'100 waiting for {path}')
        # Those past the limit were told at once.
        assert collections.Counter(got) == {503: 36}, (path, got)
        assert ask('DELETE', f'/v1/query/{id}')[0] == 204
        for t in [first, *ts]: t.join(60)
        print(path, dict(collections.Counter(got)))
        assert len(got) == 100 and set(got) == {503, 200 if body else 499}, got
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
