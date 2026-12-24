"""Clients that stop reading their results leave the server free for others, and slow ones still get everything. Starts its own server."""
import collections, http.client, os, socket, subprocess, sys, tempfile, threading, time

B = os.environ['ICEBLOOD']
BIG = b'select range a, range * 7 b from range(1500000)'
MEDIUM = b'select range a, range * 7 b from range(500000)'
STALLED = 200  # more than MAX_SLOW, 128


def ask(path, body=None, timeout=70):
    t = time.perf_counter()
    c = http.client.HTTPConnection('127.0.0.1', 8123, timeout=timeout)
    c.request('POST' if body else 'GET', path, body)
    r = c.getresponse()
    n = len(r.read())
    assert r.status == 200, (path, r.status)
    return n, time.perf_counter() - t


def start(sql, host='127.0.0.1'):
    """Asks for a result and reads none of it but the status."""
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
    s.bind((host, 0))
    s.connect(('127.0.0.1', 8123))
    s.settimeout(70)
    s.sendall(b'POST /v1/query HTTP/1.0\r\nContent-Length: %d\r\n\r\n' % len(sql) + sql)
    assert s.recv(12) == b'HTTP/1.1 200'
    return s


def rest(s, rate=None):
    n, t = 12, time.time()
    try:
        while x := s.recv(65536):
            n += len(x)
            if rate: time.sleep(max(0, t + n / rate - time.time()))
    except OSError: pass
    return n


p = subprocess.Popen([B, 'serve', '--folder', tempfile.mkdtemp()], stderr=subprocess.DEVNULL)
try:
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', 8123), 1).close(); break
        except OSError: time.sleep(.1)
    whole = rest(start(BIG))
    assert whole > 20_000_000, whole
    # From another address, on systems where all of 127/8 is this machine. It keeps the server waiting too, but with one answer.
    medium = rest(start(MEDIUM))
    other = '127.0.0.2' if sys.platform == 'linux' else '127.0.0.1'
    got = []
    slow = threading.Thread(target=lambda: got.append(rest(start(MEDIUM, other), 400_000)))
    if sys.platform == 'linux': slow.start()
    worst, socks = 0, []
    for i in range(STALLED):
        t = time.perf_counter()
        socks.append(start(BIG))
        if i % 10 == 9: ask('/v1/server')
        worst = max(worst, time.perf_counter() - t)
    print(f'{STALLED} stalled readers: the slowest answer meanwhile took {worst:.1f} s')
    assert worst < 5, worst
    for path, body in (('/v1/server', None), ('/v1/query', b'select 1')):
        took = max(ask(path, body)[1] for _ in range(5))
        print(f'{path}: {took * 1000:.0f} ms')
        assert took < 1, path
    time.sleep(4)
    if slow.is_alive(): slow.join()
    # The surplus was cut off, and no more than that. A stalled reader within the limit still gets all of its result.
    sizes = [rest(s) for s in socks]
    kept = sum(n == whole for n in sizes)
    print(f'{kept} of {STALLED} stalled readers were kept')
    assert 120 <= kept <= 128, collections.Counter(sizes)
    if got: print('slow reader from another address:', got[0], 'of', medium, 'bytes'); assert got == [medium], got
finally:
    p.kill()
    p.wait()
print('ok')
