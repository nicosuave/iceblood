"""Queries that divide --total-memory use what others leave, never hold more than all of it, and engines give memory back when they rest. This is
ClickBench's test with 10 clients in small: each query used to keep what it started with and wrote the rest to files. Only on Linux, which says
what a process holds. Starts its own server."""
import glob, http.client, os, socket, subprocess, sys, tempfile, threading, time

if sys.platform != 'linux': sys.exit('skipped: only on Linux')
B = sys.argv[1] if len(sys.argv) > 1 else os.environ['ICEBLOOD']
MB, TOTAL, CACHE, LITTLE = 1_000_000, 2000, 100, 50
with socket.create_server(('127.0.0.1', 0)) as s: PORT = s.getsockname()[1]


def engines(pid):
    """Private memory of each of the server's engines, and what they have written."""
    held, written = [], {}
    for stat in glob.glob('/proc/[0-9]*/stat'):
        try:
            if int(open(stat).read().rsplit(')', 1)[1].split()[1]) != pid: continue
            m = open(stat + 'm').read().split()
            held.append((int(m[1]) - int(m[2])) * 4096)
            written[stat] = int(next(l for l in open(stat[:-4] + 'io') if l.startswith('wchar')).split()[1])
        except (OSError, IndexError): pass
    return held, written


def grouping(rows, salt): return f'SELECT count(*), sum(n), sum(k) FROM (SELECT i * 7919 % 100000007 AS k, i % 3 AS l, count(*) AS n FROM range({rows}) t(i) WHERE i >= 0 - {salt} GROUP BY ALL)'


p = subprocess.Popen([B, 'serve', '--folder', tempfile.mkdtemp(), '--cache-memory', str(CACHE), '--total-memory', str(TOTAL), '--queries', '6', '--listen', f'127.0.0.1:{PORT}'], stderr=subprocess.DEVNULL)
wrong, most, largest, wrote, stop = [], 0, 0, {}, False


def watch():
    global most, largest
    while not stop:
        held, written = engines(p.pid)
        most, largest = max(most, sum(held)), max([largest, *held])
        wrote.update(written)
        time.sleep(.01)


def client(texts):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=200)
    for rows, sql in texts:
        c.request('POST', '/v1/query', sql)
        r = c.getresponse()
        body = r.read()
        if r.status != 200 or rows.to_bytes(8, 'little') not in body: wrong.append((sql, body[:300]))


def run(clients, first=0):
    """Runs a client for each list of texts, the first one that many seconds before the others. Returns the most that all engines held together, and one of them, the bytes written and the time."""
    global most, largest
    most = largest = 0
    before, start = sum(wrote.values()), time.perf_counter()
    all = [threading.Thread(target=client, args=(c,)) for c in clients]
    for t in all:
        t.start()
        if t is all[0]: time.sleep(first)
    for t in all: t.join()
    return most / MB, largest / MB, (sum(wrote.values()) - before) / MB, time.perf_counter() - start


try:
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', PORT), 1).close(); break
        except OSError: time.sleep(.1)
    threading.Thread(target=watch, daemon=True).start()
    # A new text starts with half at most, and has to write some to files if it gets no more. What it holds at most varies with how its tables
    # grow. It starts first, as one that starts beside others may never have more than half. The server looks every 50 ms, so on a busy machine a
    # query may be at its limit before it gets more: another text may try again.
    small = [[(20_000 + i, f'SELECT count(*) FROM range({20_000 + i})') for i in range(k, 400, 2)] for k in range(2)]
    for salt in range(1, 5):
        together, single, written, took = run([[(30_000_000, grouping(30_000_000, salt).replace('sum(k)', f'sum(k + {salt}) AS s{salt}'))], *small], first=.1)
        print(f'beside small ones a grouping held {single:.0f} MB, {written:.0f} MB written, {took:.1f} s')
        if written < LITTLE: break
    assert written < LITTLE, 'a query beside small ones gets no more than half'
    together, single, written, took = run([[(8_000_000 + 1000 * k + i, grouping(8_000_000 + 1000 * k + i, 1)) for i in range(2)] for k in range(8)])
    print(f'8 clients with groupings held {together:.0f} MB, the largest {single:.0f}, {written:.0f} MB written, {took:.1f} s')
    assert together < (TOTAL + CACHE) * 1.1, 'queries hold more than there is for all of them'
    assert not wrong, wrong[:3]
    # One that needs it all makes those that rest give back what they keep.
    for more in range(1, 5):
        together, single, written, took = run([[(30_000_000 + more, grouping(30_000_000 + more, 1))]])
        print(f'then one held {single:.0f} MB, {written:.0f} MB written, all together {together:.0f}, {took:.1f} s')
        assert together < (TOTAL + CACHE) * 1.1, 'queries hold more than there is for all of them'
        if written < LITTLE: break
    assert written < LITTLE, 'engines that rest keep memory that a query needs'
    assert not wrong, wrong[:3]
finally:
    stop = True
    p.terminate()
    p.wait()
