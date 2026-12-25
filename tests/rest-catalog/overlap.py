"""overlap.py ICEBLOOD: a server's first query after another process changed the table. The store has closed its idle connections, and the
catalog's answer about the table stops halfway for 300 ms. New connections to the store have to be open before the rest of it comes.
A repeat without a change must open none."""
import os, socket, sys, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import unchanged as u

PAUSE = 0.3
opened, held, halves, slow = [], [], [], [False]


def relay(upstream):
    """The address of a port that passes everything on to `upstream`, notes when it was connected to, and can drop its connections."""
    host, port = upstream.removeprefix("http://").split(":")
    listener = socket.create_server(("127.0.0.1", 0))

    def pump(a, b):
        try:
            while d := a.recv(65536):
                b.sendall(d)
        except OSError:
            pass
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def accept():
        while True:
            near = listener.accept()[0]
            opened.append(time.time())
            far = socket.create_connection((host, int(port)))
            held.append(near)
            for a, b in ((near, far), (far, near)):
                threading.Thread(target=pump, args=(a, b), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    return f"http://127.0.0.1:{listener.getsockname()[1]}"


class Halting(BaseHTTPRequestHandler):
    """The catalog, but while `slow` is set an answer that holds a table stops halfway."""
    protocol_version = "HTTP/1.1"
    log_message = lambda *a: None
    catalog = ""

    def do_GET(self):
        r = urllib.request.Request(self.catalog + self.path, headers={k: v for k, v in self.headers.items() if k.lower() not in ("host", "connection")})
        try:
            a = urllib.request.urlopen(r)
        except urllib.error.HTTPError as e:
            a = e
        b = a.read()
        self.send_response(a.status)
        for k in ("Content-Type", "ETag"):
            if a.headers.get(k):
                self.send_header(k, a.headers[k])
        if a.status != 304:
            self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        if slow[0] and a.status == 200 and "/tables/" in self.path:
            self.wfile.write(b[: len(b) // 2])
            self.wfile.flush()
            begin = time.time()
            time.sleep(PAUSE)
            halves.append((begin, time.time()))
            b = b[len(b) // 2 :]
        self.wfile.write(b)


def drop():
    for s in held:
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
    held.clear()
    time.sleep(0.1)
    opened.clear()


with u.store() as store:
    w = u.World(relay(store), os.path.abspath(sys.argv[1]))
    try:
        Halting.catalog = f"http://127.0.0.1:{w.cat}"
        front = ThreadingHTTPServer(("127.0.0.1", 0), Halting)
        front.daemon_threads = True
        threading.Thread(target=front.serve_forever, daemon=True).start()
        # Changes go to the catalog itself. The server asks through the front.
        w.run("create table t (a int); insert into t values (1), (2)")
        init = w.home + "/front.sql"
        open(init, "w").write(open(w.home + "/.iceblood/init.sql").read().replace(f":{w.cat}'", f":{front.server_port}'"))
        w.procs.pop().terminate()
        w.serve = u.port()
        w.procs.append(u.subprocess.Popen([w.binary, "serve", "--init", init, "--listen", f"127.0.0.1:{w.serve}", "--queries", "1"], env=w.env, stdout=u.subprocess.DEVNULL, stderr=u.subprocess.DEVNULL))
        u.up(w.serve)
        slow[0] = True
        for rows in (2, 3, 4):
            if rows > 2:
                w.run(f"insert into t values ({rows})")
            w.ask("select count(*) + 0 * sum(a) as n from t")
            drop()
            u.check("a repeat", w.ask("select count(*) + 0 * sum(a) as n from t"), rows)
            u.check("connections for a repeat", len(opened), 0)
            w.run(f"insert into t values ({rows + 1}); delete from t where a = {rows + 1}")
            drop()
            halves.clear()
            u.check("after a change", w.ask("select count(*) + 0 * sum(a) as n from t"), rows)
            u.check("answers with the table", len(halves), 1)
            u.check("connections while the answer stands still", any(halves[0][0] <= t < halves[0][1] - 0.05 for t in opened), True)
    finally:
        w.close()
print("wrong:", u.bad)
sys.exit(u.bad > 0)
