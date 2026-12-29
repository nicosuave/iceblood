"""More clients than the server takes connections: the rest wait to connect, and all get their answers. Starts its own server.

A server that is full may close a connection that was silent for a second. On a busy machine a thread here can take longer than that between
two requests, so a client that lost its connection before any of the answer came asks again on a new one, as RFC 9112, 9.3.1 has it."""
import collections, http.client, os, resource, socket, subprocess, sys, tempfile, threading, time

B = sys.argv[1] if len(sys.argv) > 1 else os.environ['ICEBLOOD']
CLIENTS, EACH = 400, 6

if sys.platform == 'win32': raise SystemExit(print('skipped: there is no limit on descriptors to set'))
p = subprocess.Popen([B, 'serve', '--listen', '127.0.0.1:0', '--folder', tempfile.mkdtemp()], stderr=subprocess.PIPE, text=True,
                     preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (480, 480)))  # a quarter for clients
try:
    port = int(p.stderr.readline().rsplit(':', 1)[1])
    said, most, again = collections.Counter(), [], []

    def client():
        c, t = http.client.HTTPConnection('127.0.0.1', port, timeout=60), time.time()
        for _ in range(EACH):
            for left in range(3, -1, -1):
                r = None
                try:
                    c.request('POST', '/v1/query', 'select 1')
                    r = c.getresponse()
                    r.read()
                    said[r.status] += 1
                    break
                except (OSError, http.client.HTTPException) as e:
                    c.close()
                    if r or not left or isinstance(e, TimeoutError):
                        said[type(e).__name__] += 1
                        break
                    again.append(e)
        most.append(time.time() - t)
        c.close()

    def crowd():
        ts = [threading.Thread(target=client) for _ in range(CLIENTS)]
        for t in ts: t.start()
        for t in ts: t.join()
        assert len(again) <= CLIENTS * EACH // 10, collections.Counter(type(e).__name__ for e in again)
        again.clear()

    crowd()
    assert said == {200: CLIENTS * EACH}, said
    print(f'{CLIENTS} clients, all {CLIENTS * EACH} answers, the last after {max(most):.1f} s')

    # Connections that say nothing make room for those that do.
    idle = [socket.create_connection(('127.0.0.1', port), 60) for _ in range(300)]
    said.clear(), most.clear()
    crowd()
    assert said == {200: CLIENTS * EACH}, said
    print(f'the same beside {len(idle)} silent ones, the last after {max(most):.1f} s')
    # Once the crowd is gone, connections are kept again.
    for s in idle: s.close()
    time.sleep(.5)
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=60)
    for _ in range(3):
        c.request('POST', '/v1/query', 'select 1')
        r = c.getresponse()
        r.read()
    assert not r.will_close
finally: p.kill()
print('ok')
