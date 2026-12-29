"""A query may hold the part of `--cache-memory` that `/dev/shm` doesn't hold, and spills rather than hold what is there a second time.

Fails on 0.3.0, which counts the whole cache towards the limit even when `/dev/shm` is full of it, and on 0.4.0, which spills with an empty `/dev/shm`.
Only on Linux with `/dev/shm`. Starts its own server."""
import glob, http.client, os, shutil, socket, subprocess, sys, tempfile, threading, time

if sys.platform != 'linux':
    print('skipped: only on Linux')
    sys.exit(0)

B = sys.argv[1] if len(sys.argv) > 1 else os.environ['ICEBLOOD']
MB = 1_000_000
SQL = (
    "SELECT count(*) AS n, sum(c) AS s FROM ("
    "SELECT u, count(*) AS c FROM ("
    "SELECT 'https://example.com/path/item/' || (i * 7919 % 6000000) AS u FROM range(12000000) t(i)"
    ") GROUP BY u ORDER BY c DESC LIMIT 10)"
)


def shm_free():
    try:
        st = os.statvfs('/dev/shm')
        return st.f_bavail * st.f_frsize
    except OSError:
        return 0


if shm_free() < 1400 * MB:
    print('skipped: /dev/shm too small for shared cache test')
    sys.exit(0)

with socket.create_server(('127.0.0.1', 0)) as s:
    PORT = s.getsockname()[1]

tmp = tempfile.mkdtemp(prefix='iceblood-shared-limit-')
p = subprocess.Popen(
    [
        B, 'serve', '--no-init', '--folder', tmp, '--temp', tmp,
        '--workers', '2', '--total-memory', '400', '--cache-memory', '1000',
        '--queries', '2', '--listen', f'127.0.0.1:{PORT}',
    ],
    stderr=subprocess.DEVNULL,
)


def run():
    """Peak private memory of an engine and peak bytes of temporary files during the query."""
    anon, temp, stop = [0], [0], threading.Event()

    def watch():
        while not stop.is_set():
            for stat in glob.glob('/proc/[0-9]*/stat'):
                try:
                    if int(open(stat).read().rsplit(')', 1)[1].split()[1]) != p.pid:
                        continue
                    for line in open(stat[:-4] + 'status'):
                        if line.startswith('RssAnon:'):
                            anon[0] = max(anon[0], int(line.split()[1]) * 1024)
                except (OSError, IndexError, ValueError):
                    pass
            size = 0
            for root, _, files in os.walk(tmp):
                for name in files:
                    try:
                        size += os.path.getsize(os.path.join(root, name))
                    except OSError:
                        pass
            temp[0] = max(temp[0], size)
            time.sleep(0.02)

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    began = time.monotonic()
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=120)
    c.request('POST', '/v1/query', SQL)
    r = c.getresponse()
    body = r.read()
    c.close()
    took = time.monotonic() - began
    stop.set()
    t.join()
    assert r.status == 200, (r.status, body[:300])
    assert (10).to_bytes(8, 'little') in body and (20).to_bytes(8, 'little') in body, 'wrong result'
    print(f'private {anon[0] / MB:.0f} MB, temporary files {temp[0] / MB:.0f} MB, {took:.2f} s')
    return anon[0], temp[0]


try:
    for _ in range(100):
        try:
            socket.create_connection(('127.0.0.1', PORT), 1).close()
            break
        except OSError:
            time.sleep(0.05)
    _, temp = run()
    assert temp < 10 * MB, f'spilled {temp / MB:.0f} MB with an empty cache of 1000 MB'
    # As if engines had shared 950 MB of what they read. All of them go by this number.
    shared, = glob.glob(f'/dev/shm/iceblood-cache-{p.pid}-*')
    with open(f'{shared}/count', 'wb') as f:
        f.write((950 * MB).to_bytes(8, 'little') + bytes(16))
    run()  # During this the server notices.
    anon, temp = run()
    assert temp >= 50 * MB, f'spilled only {temp / MB:.0f} MB beside a full cache'
    assert anon < 800 * MB, f'held {anon / MB:.0f} MB beside a full cache'
finally:
    p.terminate()
    p.wait()
    shutil.rmtree(tmp, ignore_errors=True)
