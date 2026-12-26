"""Results of slow readers leave room on the disk, and don't hold up others for long once there is none. Starts its own servers."""
import json, http.client, os, socket, subprocess, threading, time

B, W = os.environ['ICEBLOOD'], os.environ.get('ICEBLOOD_TEST_WAREHOUSE', '/tmp/iceblood-test-warehouse')
BIG = 'select * from s.lineitem'  # 6M rows


def serve(*options):
    p = subprocess.Popen([B, 'serve', '--listen', '127.0.0.1:0', '--folder', W, '--queries', '1', '--trials', '0', *options], stderr=subprocess.PIPE, text=True)
    return p, int(p.stderr.readline().rsplit(':', 1)[1])


def ask(port, method, path, body=None):
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=60)
    c.request(method, path, body)
    r = c.getresponse()
    return r.status, r.read()


def start(port, name):
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
    s.connect(('127.0.0.1', port))
    s.settimeout(60)
    s.sendall(f'POST /v1/query HTTP/1.1\r\nHost: localhost\r\nIceblood-Query-Id: {name}\r\nContent-Length: {len(BIG)}\r\n\r\n{BIG}'.encode())
    assert s.recv(12) == b'HTTP/1.1 200'
    return s


# As if the disk were full: the result can't go there.
p, port = serve('--keep-disk', str(10**17))
try:
    s = start(port, 'slow')
    time.sleep(1)
    t = time.time()
    assert ask(port, 'POST', '/v1/query', 'select 1')[0] == 200
    waited = time.time() - t
    said = json.loads(ask(port, 'GET', '/v1/query/slow')[1])
    assert said['state'] == 'failed' and said['error']['sqlstate'] == '53100', said
    assert 5 < waited < 20, waited
    s.close()
    print(f'no room: another query waits {waited:.0f} s, and the slow one ends with {said["error"]["sqlstate"]}')

    # One that reads fast enough keeps its turn, however long it takes, and one that nobody waits for has all the time.
    s, n = start(port, 'steady'), 0
    other = threading.Thread(target=lambda: got.append(ask(port, 'POST', '/v1/query', 'select 2')[0]))
    got, t = [], time.time()
    other.start()
    while not (tail := s.recv(1 << 20)).endswith(b'\r\n0\r\n\r\n'):
        assert tail, n
        n += len(tail)
        time.sleep(max(0, t + n / 30e6 - time.time()))
    other.join()
    assert got == [200] and n > 200_000_000, (got, n)
    print(f'a steady reader gets all {n / 1e6:.0f} MB in {time.time() - t:.0f} s')
finally: p.kill()

# With room it goes to the disk, and nobody waits.
p, port = serve()
try:
    s, t = start(port, 'slow'), time.time()
    assert ask(port, 'POST', '/v1/query', 'select 1')[0] == 200
    assert time.time() - t < 8, time.time() - t
    s.close()
    print(f'with room: another query waits {time.time() - t:.1f} s')
finally: p.kill()
print('ok')
