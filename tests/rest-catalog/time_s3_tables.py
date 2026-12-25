"""time_s3_tables.py OLD NEW [SNAPSHOTS]: the first query after a commit by another process, and a repeat of it, of a small table of S3 Tables whose
metadata file has thousands of snapshots, in two builds that take turns. The delays are assumed: 100 ms to
load a table that has changed, 25 ms to the store's first byte and 90 MB/s a connection. Connections cost nothing, as there is no TLS."""
import http.client, statistics, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import unchanged
from s3_tables import Tables

FIRST, RATE, BODIES = .025, 90e6, {}


class Far(BaseHTTPRequestHandler):
    """The store at `near`, further away for reads. Its objects never change."""
    protocol_version, disable_nagle_algorithm, near = 'HTTP/1.1', True, ''
    log_message = lambda *a: None

    def ask(s, headers, body=None):
        c = http.client.HTTPConnection(Far.near)
        c.request(s.command, s.path, body, headers)
        r = c.getresponse(); b = r.read(); c.close()
        return r, b

    def send(s, code, headers, body):
        s.send_response(code)
        for k, v in headers: s.send_header(k, v)
        s.send_header('Content-Length', str(len(body))); s.end_headers()
        for i in range(0, len(body), 1 << 18):
            t = time.perf_counter(); s.wfile.write(body[i:i + (1 << 18)])
            if len(body) > 1 << 18: time.sleep(max(len(body[i:i + (1 << 18)]) / RATE - (time.perf_counter() - t), 0))

    def do_GET(s):
        came = time.perf_counter()
        if s.path not in BODIES:
            r, b = s.ask({k: v for k, v in s.headers.items() if k.lower() not in ('range', 'host')})
            if r.status != 200: return s.send(r.status, [], b)
            BODIES[s.path] = b
        b = BODIES[s.path]; n = len(b); a, z = 0, n; at = s.headers.get('Range')
        if at:
            x, y = at[6:].split('-')
            a, z = (max(n - int(y), 0), n) if not x else (int(x), min(int(y or n) + 1, n))
        time.sleep(max(FIRST - (time.perf_counter() - came), 0))
        s.send(206 if at else 200, [('ETag', '"1"'), ('Content-Range', f'bytes {a}-{z - 1}/{n}')] if at else [('ETag', '"1"')], b[a:z])

    def do_PUT(s):
        r, b = s.ask(dict(s.headers), s.rfile.read(int(s.headers.get('Content-Length') or 0)))
        s.send(r.status, [('ETag', r.headers.get('ETag', ''))], b)
    do_POST = do_DELETE = do_HEAD = do_PUT


def main():
    snapshots = sys.argv[3] if len(sys.argv) > 3 else '5000'
    with unchanged.store() as near:
        Far.near = near[7:]
        far = ThreadingHTTPServer(('127.0.0.1', 0), Far); far.daemon_threads = True
        threading.Thread(target=far.serve_forever, daemon=True).start()
        worlds = [Tables(f'http://127.0.0.1:{far.server_port}', b, S3TABLES='yes', ETAG='bare', SNAPSHOTS=snapshots, LOAD_MS='100') for b in sys.argv[1:3]]
        took = {}
        for w in worlds: w.run('create table t (a int); insert into t values (0)'); w.ask('select sum(a) from t')
        for i in range(1, 11):
            for k, w in enumerate(worlds):
                # The file has these snapshots once more for each commit, so the table is made anew.
                w.run(f'drop table t; create table t (a int); insert into t values (0)'); w.ask('select sum(a) from t'); w.ask('select sum(a) from t')
                w.run(f'insert into t values ({i})')
                for what in ('after a commit', 'again'):
                    t = time.perf_counter(); got = w.ask('select sum(a) from t'); took.setdefault((what, k), []).append((time.perf_counter() - t) * 1e3)
                    unchanged.check(what, got, i)
        for (what, k), ts in sorted(took.items()): print(f'{sys.argv[1 + k]}, {what}: median {statistics.median(ts):.1f} ms, least {min(ts):.1f} ms')
        print('metadata file:', max(len(b) for p, b in BODIES.items() if p.endswith('.metadata.json')), 'bytes')
        for w in worlds: w.close()
    sys.exit(unchanged.bad > 0)


if __name__ == '__main__': main()
