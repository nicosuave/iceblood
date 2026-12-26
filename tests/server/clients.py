"""What clients do to each other: one with hundreds of queries doesn't hold up one with a single query, idle connections hold next to no
memory, and the system asks whether their machines are still there. Only on Linux, where one machine can come from many addresses. Starts its own servers."""
import http.client, os, socket, subprocess, sys, tempfile, threading, time

if sys.platform != 'linux': sys.exit('skipped: only on Linux')
B = os.environ['ICEBLOOD']


def serve(*options):
    p = subprocess.Popen([B, 'serve', '--folder', tempfile.mkdtemp(), *options], stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', 8123), 1).close(); break
        except OSError: time.sleep(.1)
    return p


def connect(source): return http.client.HTTPConnection('127.0.0.1', 8123, timeout=100, source_address=(source, 0))


def ask(c, sql):
    t = time.perf_counter()
    c.request('POST', '/v1/query', sql)
    r = c.getresponse()
    body = r.read()
    assert r.status == 200, body
    return time.perf_counter() - t, body


def beside(flood, one, clients=200, times=8):
    """The longest that a client waits for `one`, asked again and again, while `clients` connections from another address ask for `flood`."""
    stop, done = threading.Event(), []

    def push():
        c = connect('127.0.0.2')
        while not stop.is_set():
            try: done.append(ask(c, flood)[0])
            except (OSError, http.client.HTTPException): return
    p = serve('--queries', '2', '--workers', '1')
    try:
        c = connect('127.0.0.3')
        alone = max(ask(c, one)[0] for _ in range(3))
        ts = [threading.Thread(target=push, daemon=True) for _ in range(clients)]
        for t in ts: t.start()
        time.sleep(3)
        worst = max(ask(c, one)[0] for _ in range(times))
        stop.set()
    finally:
        p.kill(); p.wait()
    for t in ts: t.join()
    print(f'alone {alone * 1000:.0f} ms, beside {clients} others {worst * 1000:.0f} ms at worst; they had {len(done)} answers, the slowest after {max(done, default=0):.1f} s')
    return alone, worst


# About a second each, so that all turns are taken for long: at worst the one waits for a turn and has half of a core.
LONG = 'select count(*) from range(10000) a, range(10000) b where (a.range * b.range) % 7 = 3'
alone, worst = beside(LONG, LONG)
assert worst < 8 * alone + 1, 'a long query waited for those of another client'
alone, worst = beside(LONG, 'select 1')
assert worst < 2, 'a short query waited for the long ones of another client'
alone, worst = beside('select 1', 'select 1')
assert worst < .5, 'a short query waited for those of another client'

p = serve()
try:
    def private():
        with open(f'/proc/{p.pid}/smaps_rollup') as f: return sum(int(x.split()[1]) for x in f if x.startswith('Private_')) / 1024
    before, idle = private(), [connect('127.0.0.1') for _ in range(400)]
    for c in idle: ask(c, 'select 1' + ' ' * 60_000)
    time.sleep(1)
    grown = private() - before
    print(f'{len(idle)} idle connections: {grown:.0f} MB')
    assert grown < 20
    # The kind of timer that runs for a connection is 2 when that is the one of keepalive.
    with open('/proc/net/tcp') as f: timers = {x.split()[5][:2] for x in list(f)[1:] if x.split()[1].endswith(f':{8123:04X}') and x.split()[3] == '01'}
    assert timers == {'02'}, timers
finally:
    p.kill(); p.wait()
print('clients: all right')
