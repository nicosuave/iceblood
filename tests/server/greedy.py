"""Clients that hold connections without a use for them keep nobody else out. Starts its own servers.

One has a token, and the clients don't know it. The other lets clients open few files, over TLS."""
import http.client, os, resource, socket, ssl, subprocess, sys, tempfile, threading, time

B = os.environ['ICEBLOOD']
W = os.environ.get('ICEBLOOD_TEST_WAREHOUSE', '/tmp/iceblood-test-warehouse')
AUTH = {'Authorization': 'Bearer sesame'}
resource.setrlimit(resource.RLIMIT_NOFILE, (min(6000, resource.getrlimit(resource.RLIMIT_NOFILE)[1]),) * 2)


def serve(port, *options, files=None, token='sesame'):
    limit = (lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (files, files))) if files else None
    p = subprocess.Popen([B, 'serve', '--folder', W, '--listen', f'127.0.0.1:{port}', *options],
                         env={**os.environ, 'ICEBLOOD_TOKEN': token}, preexec_fn=limit)
    time.sleep(1)
    return p


def probe(port, tls=None, sql=b'select 1', timeout=8):
    """Seconds that a client with the token waits for its answer on a new connection."""
    t = time.time()
    c = http.client.HTTPSConnection('localhost', port, context=tls, timeout=timeout) if tls else http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    c.request('POST', '/v1/query', sql, AUTH)
    r = c.getresponse()
    r.read()
    assert r.status == 200, r.status
    c.close()
    return time.time() - t


def connections(port, n, first=b''):
    out = []
    for _ in range(n):
        s = socket.create_connection(('127.0.0.1', port))
        if first: s.sendall(first)
        s.setblocking(False)
        out.append(s)
    return out


def push(socks, data):
    for s in socks:
        try: s.send(data)
        except OSError: pass


def closed_within(s, seconds):
    s.setblocking(True)
    s.settimeout(seconds)
    try:
        while s.recv(65536): pass
    except TimeoutError: return False
    except OSError: pass
    return True


def close(socks):
    for s in socks: s.close()


p = serve(8123)
try:
    # Many requests without the token, whose answers nobody reads.
    socks = connections(8123, 100)
    for _ in range(20): push(socks, b'GET /v1/server HTTP/1.1\r\n\r\n' * 2000); time.sleep(.02)
    print('unread refusals:', round(probe(8123), 2), 's'); close(socks)
    # Bodies that don't come. Only a client with the token gets this far.
    socks = connections(8123, 200, b'POST /v1/query HTTP/1.1\r\nAuthorization: Bearer sesame\r\nContent-Length: 9\r\n\r\nsel')
    print('bodies on their way:', round(probe(8123), 2), 's')
    push(socks[:1], b'ect 1 ')
    socks[0].setblocking(True); assert socks[0].recv(100).startswith(b'HTTP/1.1 200'), 'a slow body was lost'
    close(socks)
    # A head that comes a byte at a time.
    s = connections(8123, 1, b'GET /v1/server HTTP/1.1\r\nX: ')[0]
    t = time.time()
    def drip():
        while time.time() - t < 14: push([s], b'x'); time.sleep(.5)
    d = threading.Thread(target=drip); d.start()
    assert closed_within(s, 15), 'an endless head is still welcome'
    print('endless head: closed after', round(time.time() - t, 1), 's'); assert 8 < time.time() - t < 14; d.join()
    # A client that reads 100 KB a second gets all it asked for.
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536); s.connect(('127.0.0.1', 8123))
    q = b'select k, comment, price from s.lineitem order by k limit 200000'
    c = http.client.HTTPConnection('127.0.0.1', 8123); c.request('POST', '/v1/query', q, AUTH); whole = len(c.getresponse().read())
    s.sendall(b'POST /v1/query HTTP/1.0\r\nAuthorization: Bearer sesame\r\nContent-Length: %d\r\n\r\n' % len(q) + q)
    n, t = 0, time.time()
    while (x := s.recv(20_000)):
        n += len(x)
        time.sleep(max(0, t + n / 100_000 - time.time()))
    assert n > whole > 6_000_000, (n, whole)
    print('slow reader:', n, 'bytes in', round(time.time() - t), 's')
finally:
    p.kill(); p.wait()

if 'ICEBLOOD_TEST_CERT' in os.environ:
    cert = os.environ['ICEBLOOD_TEST_CERT']
    tls = ssl.create_default_context(cafile=cert)
    p = serve(8443, '--cert', cert, '--key', cert.replace('cert.pem', 'key.pem'), files=1024)
    try:
        # More connections than it may open files.
        for first in (b'', b'\x16'):
            socks = connections(8443, 1500, first)
            print('silent' if not first else 'half a handshake', 'x 1500:', round(probe(8443, tls), 2), 's')
            assert sum(closed_within(s, .001) for s in socks[:100]) == 100, 'the oldest had to go'
            close(socks)
        s = connections(8443, 1, b'\x16')[0]
        t = time.time()
        assert closed_within(s, 15)
        print('half a handshake: closed after', round(time.time() - t, 1), 's')
    finally:
        p.kill(); p.wait()
print('ok')
