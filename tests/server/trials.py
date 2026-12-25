"""While a long query has the only place, short ones that wait are answered from the spare one. What isn't short waits on in its old order, runs
once as far as anyone can tell, and can be cancelled or left. Starts its own servers."""
import http.client, json, os, socket, subprocess, tempfile, threading, time

B = os.environ['ICEBLOOD']
LONG = 'select count(*) from range(3000000) a, range(3000000) b where a.range * b.range % 7 = {}'


def ask(sql, id=None, method='POST', path='/v1/query', timeout=60):
    c = http.client.HTTPConnection('127.0.0.1', 8123, timeout=timeout)
    t = time.perf_counter()
    c.request(method, path, sql, {'Iceblood-Query-Id': id} if id else {})
    r = c.getresponse()
    r.body = r.read()
    return r.status, time.perf_counter() - t, r.body


def begin(sql, id, into):
    def one():
        try: into.append((id, ask(sql, id)[0]))
        except OSError: into.append((id, 0))
    t = threading.Thread(target=one, daemon=True)
    t.start()
    return t


def state(id): return json.loads(ask(None, method='GET', path=f'/v1/query/{id}')[2]).get('state')


def cancel(id): assert ask(None, method='DELETE', path=f'/v1/query/{id}')[0] == 204


def serve(*options):
    p = subprocess.Popen([B, 'serve', '--no-init', '--folder', tempfile.mkdtemp(), '--queries', '1', *options], stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', 8123), 1).close(); break
        except OSError: time.sleep(.1)
    return p


p = serve('--allow-writes')
try:
    # Both engines are up from here on.
    ended = []
    first = begin(LONG.format(1), 'first', ended)
    time.sleep(.5)
    assert ask('select 1')[0] == 200
    for i in range(20):
        status, took, _ = ask(f'select {i}')
        assert status == 200 and took < .4, (status, took)
    assert ask(None, method='GET', path='/v1/namespaces')[1] < .4 and ask('select 1', path='/v1/schema')[1] < .4
    assert state('first') == 'running'
    print('short ones pass')

    # A long one is tried, and waits on. The next of its kind isn't tried, so the spare place stays free.
    second = begin(LONG.format(2), 'second', ended)
    time.sleep(1)
    third = begin(LONG.format(3), 'third', ended)
    time.sleep(.05)
    status, took, _ = ask('select 2')
    assert status == 200 and took < .3 and state('second') == state('third') == 'running' and not ended, (status, took, ended)
    cancel('second')
    second.join(2)
    assert ended == [('second', 499)] and state('first') == 'running', ended
    print('long ones wait')

    # One whose trial is under way is cancelled, and one's client leaves. Neither keeps the spare place.
    fourth = begin('select sum(a.range % 5) from range(3000000) a, range(3000000) b', 'fourth', ended)
    time.sleep(.2)
    cancel('fourth')
    fourth.join(2)
    assert ended[1:] == [('fourth', 499)], ended
    left = http.client.HTTPConnection('127.0.0.1', 8123)
    left.request('POST', '/v1/query', 'select max(a.range % 5) from range(3000000) a, range(3000000) b', {'Iceblood-Query-Id': 'left'})
    time.sleep(.2)
    left.close()
    time.sleep(.5)
    assert state('left') == 'cancelled' and ask('select 3')[1] < .4
    print('cancelled and left')

    # What isn't a query has no trial, and what a client sends behind a query that is tried in vain is answered after it.
    change = begin("create table made as select 7 as x", 'change', ended)
    slow = b"select count(*) from range(60000) a, range(60000) b where a.range * b.range % 7 = 3"
    both = socket.create_connection(('127.0.0.1', 8123), 60)
    both.sendall(b'POST /v1/query HTTP/1.1\r\nContent-Length: %d\r\n\r\n%sPOST /v1/query HTTP/1.1\r\nContent-Length: 8\r\n\r\nselect 1' % (len(slow), slow))
    time.sleep(1)
    assert state('change') == 'running'
    cancel('first')
    first.join(5)
    time.sleep(.3)
    assert state('third') == 'running' and state('change') == 'running'  # The third came before it.
    cancel('third')
    heard = b''
    while heard.count(b'HTTP/1.1 200') < 2 or not heard.endswith(b'0\r\n\r\n'):
        more = both.recv(65536)
        assert more, heard
        heard += more
    both.close()
    change.join(10)
    assert ended[-1] == ('change', 200), ended
    status, _, body = ask('select count(*) from made')
    assert status == 200, body
    print('in order')
finally:
    p.kill()
    p.wait()

# A trial counts as waiting.
p = serve('--max-waiting', '0')
try:
    ended = []
    first = begin(LONG.format(1), 'first', ended)
    time.sleep(1)
    assert ask('select 1')[0] == 503
finally:
    p.kill()
    p.wait()
print('ok')
