"""An engine that doesn't stop when its query is cancelled is ended, so that it can't keep a place for good.

An engine held by SIGSTOP stands for one that is stuck. Starts its own server, with two places for queries."""
import http.client, os, signal, socket, subprocess, threading, time

B = os.environ['ICEBLOOD']
Q = b'select count(*) from s.lineitem a, s.lineitem b where a.price < b.price and a.q > b.q'


def ask(method, path, body=None, timeout=100, **headers):
    c = http.client.HTTPConnection('127.0.0.1', 8123, timeout=timeout)
    c.request(method, path, body, headers)
    r = c.getresponse()
    return r.status, r.read()


def engines(p):
    out = subprocess.run(['pgrep', '-P', str(p.pid)], capture_output=True, text=True).stdout.split()
    there = set()
    for x in out:
        try:
            if open(f'/proc/{x}/stat').read().rsplit(')', 1)[1].split()[0] != 'Z': there.add(int(x))
        except FileNotFoundError: pass  # it ended meanwhile
    return there


def busy(p):
    """The engine that works."""
    def ticks(e): return sum(map(int, open(f'/proc/{e}/stat').read().rsplit(')', 1)[1].split()[11:13]))
    before = {e: ticks(e) for e in engines(p)}
    time.sleep(.5)
    return max(before, key=lambda e: ticks(e) - before[e])


p = subprocess.Popen([B, 'serve', '--folder', os.environ.get('ICEBLOOD_TEST_WAREHOUSE', '/tmp/iceblood-test-warehouse')])
try:
    time.sleep(1)
    for how in ('cancelled', 'left', 'schema'):
        answers = []
        s = socket.create_connection(('127.0.0.1', 8123))
        if how == 'cancelled':
            t = threading.Thread(target=lambda: answers.append(ask('POST', '/v1/query', Q, **{'Iceblood-Query-Id': how})))
            t.start()
        elif how == 'left':
            s.sendall(b'POST /v1/query HTTP/1.1\r\nHost: localhost\r\nIceblood-Query-Id: left\r\nContent-Length: %d\r\n\r\n' % len(Q) + Q)
        else:
            stopped = engines(p)
            for e in stopped: os.kill(e, signal.SIGSTOP)
            s.sendall(b'POST /v1/schema HTTP/1.1\r\nHost: localhost\r\nContent-Length: 8\r\n\r\nselect 1')
        time.sleep(.5)
        if how != 'schema':
            stopped = {busy(p)}
            for e in stopped: os.kill(e, signal.SIGSTOP)
        if how == 'cancelled': ask('DELETE', f'/v1/query/{how}')
        s.close()
        t0 = time.time()
        while stopped <= engines(p):
            assert time.time() - t0 < 12, 'the engine is still there'
            time.sleep(.05)
        print(how, 'ended after', round(time.time() - t0, 1), 's')
        assert time.time() - t0 > 2
        if how == 'cancelled':
            t.join()
            assert answers[0][0] == 499, answers
        if how != 'schema': assert b'cancelled' in ask('GET', f'/v1/query/{how}')[1]
        for e in stopped & engines(p): os.kill(e, signal.SIGKILL)
        time.sleep(.2)
        # Both places are free.
        assert [ask('POST', '/v1/query', b'select 1', timeout=10)[0] for _ in range(8)] == [200] * 8
finally:
    for e in engines(p): os.kill(e, signal.SIGCONT)
    p.kill()
    p.wait()
print('ok')
