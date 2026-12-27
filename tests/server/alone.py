"""A query that runs alone may hold all that queries divide, and gives half of it back once another needs memory. Only on Linux, which says what
a process holds. Starts its own servers."""
import glob, http.client, os, socket, subprocess, sys, tempfile, threading, time

if sys.platform != 'linux': sys.exit('skipped: only on Linux')
B = os.environ['ICEBLOOD']
SQL = 'SELECT count(*), sum(n), sum(k) FROM (SELECT i * 7919 % 100000007 AS k, i % 3 AS l, count(*) AS n FROM range({}) t(i) GROUP BY ALL)'
MB = 1_000_000


def held(pid):
    """Private memory of each of the server's engines."""
    out = []
    for stat in glob.glob('/proc/[0-9]*/stat'):
        try:
            if int(open(stat).read().rsplit(')', 1)[1].split()[1]) != pid: continue
            m = open(stat + 'm').read().split()
            out.append((int(m[1]) - int(m[2])) * 4096)
        except (OSError, IndexError): pass
    return out


def run(first, second=None, *options):
    """Groups `first` rows, and `second` once an engine holds 900 MB. Returns the most that an engine held before that, and when both were done."""
    p = subprocess.Popen([B, 'serve', '--folder', tempfile.mkdtemp(), '--cache-memory', '100', '--total-memory', '2000', '--queries', '2', *options], stderr=subprocess.DEVNULL)
    took, wrong = {}, []

    def ask(rows):
        c = http.client.HTTPConnection('127.0.0.1', 8123, timeout=100)
        c.request('POST', '/v1/query', SQL.format(rows))
        r = c.getresponse()
        body = r.read()
        if r.status != 200 or rows.to_bytes(8, 'little') not in body: wrong.append(body[:300])
        took[rows] = time.perf_counter() - start
    try:
        for _ in range(100):
            try: socket.create_connection(('127.0.0.1', 8123), 1).close(); break
            except OSError: time.sleep(.1)
        start = time.perf_counter()
        a, b = threading.Thread(target=ask, args=(first,)), None
        a.start()
        most = 0
        while a.is_alive():
            if b is None:
                most = max([most, *held(p.pid)])
                if second and most > 900 * MB:
                    b = threading.Thread(target=ask, args=(second,))
                    b.start()
            time.sleep(.01)
        if b: b.join()
        assert not wrong, wrong
        return most, took
    finally:
        p.terminate()
        p.wait()


alone, t = run(30_000_000)
# With a fixed limit for engines there is no surplus.
half, u = run(30_000_000, None, '--engine-memory', '12000')
print(f'alone it held {alone / MB:.0f} MB and took {t[30_000_000]:.1f} s, with half {half / MB:.0f} MB and {u[30_000_000]:.1f} s')
assert alone > half * 1.25, 'a query that runs alone gets no more than half'
_, t = run(90_000_000, 15_000_000)
print(f'one that came later was done after {t[15_000_000]:.1f} s, the first after {t[90_000_000]:.1f} s')
assert t[15_000_000] < t[90_000_000] - .5, 'the second had to wait until the first was done'
