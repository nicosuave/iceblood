"""Ctrl-C while a statement waits for the catalog or the store, at every request that it makes.

    stopping.py ICEBLOOD S3SIM [WORD]     needs boto3 and pyiceberg; WORD picks the statements that have it

Each statement runs in a shell, with a catalog and a store that keep the answer to one request back, another one in each run. Ctrl-C then
has to end it at once while it reads. Once it has sent a commit it has to wait and say what became of that. Whatever it says must be true:
the table has the rows if it answers, and is as before if it was interrupted. The statement after it must never run.
"""
import http.client, os, pty, re, select, signal, socket, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ICE, SIM, ONLY = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else ""
W, bad, runs = tempfile.mkdtemp(prefix="stopping-"), 0, 0


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


SIM_PORT, CAT_PORT = port(), port()


class Front:
    """Passes requests on, and holds the answer to number `hold` until `go` is set."""
    def __init__(self, to):
        front = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            log_message = lambda *a: None

            def do(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                n = note(self.command, self.path + ' ' + (self.headers.get('Range') or ''))
                c = http.client.HTTPConnection("127.0.0.1", to, timeout=60)
                c.request(self.command, self.path, body, {k: v for k, v in self.headers.items()})
                r = c.getresponse()
                got = r.read()
                # A read that takes long is asked for twice.
                if n >= 0 and (n == Plan.hold or n > Plan.hold >= 0 and self.command == 'GET' and Plan.log[n] == Plan.log[Plan.hold]):
                    Plan.held.set(); Plan.go.wait(30)
                try:
                    self.send_response(r.status)
                    for k, v in r.getheaders():
                        if k.lower() not in ("content-length", "transfer-encoding", "connection", "date", "server"): self.send_header(k, v)
                    self.send_header("Content-Length", r.getheader("Content-Length") if self.command == "HEAD" else str(len(got)))
                    self.end_headers()
                    self.wfile.write(got)
                except OSError: self.close_connection = True

            do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do

        class S(ThreadingHTTPServer):
            daemon_threads = True
            def handle_error(self, *a): pass

        self.s = S(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.s.server_port}"
        threading.Thread(target=self.s.serve_forever, daemon=True).start()


class Plan:
    log, hold, on, lock, held, go = [], -1, False, threading.Lock(), threading.Event(), threading.Event()


def note(how, path):
    """Counts a request while a statement is watched."""
    with Plan.lock:
        if not Plan.on: return -2
        Plan.log.append((how, path)); return len(Plan.log) - 1


os.makedirs(f"{W}/buckets/lake")
store, catalog = Front(SIM_PORT), Front(CAT_PORT)
env = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "ICEBERG_", "ICEBLOOD_"))} | dict(AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test", AWS_REGION="us-east-1", AWS_ENDPOINT_URL=store.url, ICEBERG_CATALOG_URI=catalog.url, TERM="dumb")
others = [subprocess.Popen([SIM, "--port", str(SIM_PORT), f"{W}/buckets"], stdout=subprocess.DEVNULL),
          subprocess.Popen([sys.executable, str(Path(__file__).parent / "rest_catalog.py"), str(CAT_PORT), store.url, "lake"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]


def ice(sql):
    r = subprocess.run([ICE, "--no-init", "--mode", "csv", sql], capture_output=True, text=True, env=env)
    if r.returncode: raise RuntimeError(f"{sql}\n{r.stderr}")
    return r.stdout.strip()


class Shell:
    def __init__(self):
        self.me, its = pty.openpty()
        self.p = subprocess.Popen([ICE, "--no-init"], stdin=its, stdout=its, stderr=its, env=env, start_new_session=True)
        os.close(its)
        self.seen = b""
        # What is typed before the prompt is there is lost.
        self.until(rb"default> ", 10)

    def until(self, what, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if select.select([self.me], [], [], .01)[0]:
                try: self.seen += os.read(self.me, 65536)
                except OSError: return False
            if re.search(what, self.seen): return True
        return False


def fail(sql, at, what, shell):
    global bad
    bad += 1
    print("BAD", what, "\n   ", sql, "\n    held:", at, "\n    shell:", shell.seen[-500:], flush=True)


def run(sql, hold):
    """Runs `sql` with the answer to request `hold` kept back. Returns whether there was such a request."""
    global runs
    ice("drop table if exists default.t"); ice("drop table if exists default.c")
    ice("create table default.t as select x::bigint id, x % 7 k, 'a' || x s from range(1000) r(x)")
    ice("insert into default.t select x, x % 7, 'b' || x from range(1000, 1500) r(x)")
    state = lambda: ice("select count(*), sum(id * k + length(s)) from default.t") + ("" if "create" not in sql else ice("select count(*) from default.c") if "c" in ice("select table_name from information_schema.tables where table_name = 'c'").split() else "none")
    was = state()
    s = Shell()
    Plan.log, Plan.hold, Plan.held, Plan.go, Plan.on = [], hold, threading.Event(), threading.Event(), True
    os.write(s.me, f"{sql}; select 70000 + 777 as after_it;\r".encode())
    s.seen = b""
    end = time.time() + 30
    while not Plan.held.is_set() and not s.until(b"70777", .02):
        if time.time() > end:
            fail(sql, f"{hold}, after {len(Plan.log)} requests", "neither an answer nor that request in 30 s", s)
            break
    if not Plan.held.is_set():
        Plan.on = False; s.p.kill(); os.close(s.me)
        return False
    how, path = Plan.log[hold]
    if how == "GET" and (how, path) in Plan.log[:hold]:
        # The second of two that ask for the same: the statement has its answer.
        Plan.go.set(); Plan.on = False; s.p.kill(); s.p.wait(); os.close(s.me)
        return True
    runs += 1
    sent = any(h == "POST" and ("/tables/" in p or "/transactions" in p or p.endswith("/tables")) for h, p in Plan.log) or any(h in ("PUT", "DELETE", "POST") for h, _ in Plan.log)
    time.sleep(.05)
    t = time.time()
    s.p.send_signal(signal.SIGINT)
    at = f"{hold} {how} {path[:120]}"
    over = s.until(b"nterrupted|Count|rror", .6 if sent else 3)
    took = time.time() - t
    if not sent and (not over or b"nterrupted" not in s.seen or took > .4): fail(sql, at, f"it reads, and isn't interrupted at once ({took:.2f} s)", s)
    Plan.go.set()
    if not s.until(b"nterrupted|Count|rror|Success", 15): fail(sql, at, "it never ends", s)
    s.until(b"70777", .15)
    Plan.on = False
    if b"70777" in s.seen: fail(sql, at, "the statement after it ran", s)
    os.write(s.me, b"select 80000 + 888 as alive;\r")
    if not s.until(b"80888", 10): fail(sql, at, "the shell doesn't go on", s)
    changed, stopped = state() != was, b"rror" in s.seen
    if not sql.startswith("select") and changed == stopped: fail(sql, at, f"it says {'interrupted' if stopped else 'done'}, but the table {'changed' if changed else 'is as before'}", s)
    kinds[(how, "interrupted" if stopped else "done")] = kinds.get((how, "interrupted" if stopped else "done"), 0) + 1
    s.p.kill(); s.p.wait(); os.close(s.me)
    return True


try:
    for _ in range(100):
        try: ice("select 1 from information_schema.tables limit 1"); break
        except RuntimeError: time.sleep(.1)
    for sql in ["select count(*), max(s) from default.t where id > 3", "select count(*) from default.t a join default.t b on a.id = b.k", "insert into default.t select id + 5000, k, s from default.t where k = 1", "delete from default.t where id % 5 = 0",
                "update default.t set k = k + 1 where id < 40", "merge into default.t using (select 7 i) n on t.id = n.i when matched then update set k = 100 when not matched then insert values (1, 1, 'x')", "create table default.c as select * from default.t"]:
        if ONLY not in sql: continue
        kinds, n = {}, 0
        while n < 60 and run(sql, n): n += 1
        print(f"{n} requests: {sql[:60]}: " + ", ".join(f"{v} {k[0]} {k[1]}" for k, v in sorted(kinds.items())), flush=True)
finally:
    for p in others: p.kill()
print(f"{runs} stops, {bad} wrong")
sys.exit(bad > 0)
