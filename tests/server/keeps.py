"""An engine keeps the memory of a large grouping for the next query while the machine has enough, and gives it back after 10 s without one.
Only on Linux, which says what a process holds. Starts its own server."""
import glob, http.client, os, socket, subprocess, sys, tempfile, time

if sys.platform != 'linux': sys.exit('skipped: only on Linux')
B = sys.argv[1] if len(sys.argv) > 1 else os.environ['ICEBLOOD']
SQL = 'SELECT count(*), sum(n) FROM (SELECT i * 7919 % 100000007 AS k, count(*) AS n FROM range(30000000) t(i) GROUP BY ALL)'
MB = 1_000_000
# What an engine can't give back is less than that. One that gave it back at once has 20 MB after the query.
REST = 300 * MB


def engines(pid):
    """Private memory of the server's engines, and their page faults so far."""
    held = faults = 0
    for stat in glob.glob('/proc/[0-9]*/stat'):
        try:
            x = open(stat).read().rsplit(')', 1)[1].split()
            if int(x[1]) != pid: continue
            m = open(stat + 'm').read().split()
            held, faults = held + (int(m[1]) - int(m[2])) * 4096, faults + int(x[7])
        except (OSError, IndexError): pass
    return held, faults


def ask():
    c = http.client.HTTPConnection('127.0.0.1', 8123, timeout=100)
    c.request('POST', '/v1/query', SQL)
    r = c.getresponse()
    body = r.read()
    assert r.status == 200 and (30_000_000).to_bytes(8, 'little') in body, body[:300]


def available():
    """The part of the machine's memory that is available."""
    x = {l.split(':')[0]: int(l.split()[1]) for l in open('/proc/meminfo')}
    return x['MemAvailable'] / x['MemTotal']


p = subprocess.Popen([B, 'serve', '--folder', tempfile.mkdtemp(), '--total-memory', '8000'], stderr=subprocess.DEVNULL)
try:
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', 8123), 1).close(); break
        except OSError: time.sleep(.1)
    ask()
    ask()
    before, room = engines(p.pid), available()
    ask()
    kept, faults = engines(p.pid)[0], engines(p.pid)[1] - before[1]
    print(f'{kept / MB:.0f} MB kept, {faults} page faults in the third run, {room:.0%} of the memory available')
    # With less room it goes back at once, as it did before.
    if room > .6: assert kept > 200 * MB, kept
    until = time.time() + 30
    while engines(p.pid)[0] > REST and time.time() < until: time.sleep(.5)
    rest = engines(p.pid)[0]
    print(f'{rest / MB:.0f} MB after a rest')
    assert rest <= min(REST, kept * .8), rest
    ask()
finally:
    p.terminate()
    p.wait()
