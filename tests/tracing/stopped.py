"""stopped.py ICEBLOOD: profiles and traces of statements that a signal, Ctrl-C in the shell, a cancel or an error ends, over a store that
takes requests and never answers. See README.md."""
import http.client, json, os, pty, select, signal, socket, subprocess, sys, tempfile, threading, time

from sink import Sink

if len(sys.argv) != 2: sys.exit("usage: python stopped.py ICEBLOOD")
binary, tmp = os.path.abspath(sys.argv[1]), tempfile.mkdtemp()
failed = []
# Collectors may take a second at the end, everything else has to be quick.
SOON = 1.0


def check(what, ok, more=""):
    print(("ok      " if ok else "FAILED  ") + what + ("" if ok else f"  {more}"), flush=True)
    if not ok: failed.append(what)


class Mute:
    """A server that reads and never answers."""
    def __init__(self):
        self.asked, self.kept = threading.Event(), []
        self.s = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.s.getsockname()[1]}"
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            c, _ = self.s.accept()
            self.kept.append(c)
            threading.Thread(target=self.read, args=(c,), daemon=True).start()

    def read(self, c):
        while c.recv(65536): self.asked.set()


mute = Mute()
base = {k: v for k, v in os.environ.items() if not k.startswith(("OTEL_", "TRACE", "ICEBLOOD_", "ICEBERG_", "AWS_"))}
base |= dict(AWS_ACCESS_KEY_ID="AKIA", AWS_SECRET_ACCESS_KEY="x", AWS_REGION="us-east-1", AWS_ENDPOINT_URL=mute.url)
PATH = f"{tmp}/p.json"
LONG = "select count(*), sum(hash(x * y)) from range(3000000) a(x), range(1000000) b(y) where x % 7 <> y % 5"
SORT = "select count(*) from (select hash(x) h, row_number() over (order by hash(x), x) r from range(400000000) t(x)) where h = r"
TABLE = "select * from orders"
READ, WRITE = "select * from 's3://lake/x.parquet'", "copy (select x from range(100000) t(x)) to 's3://lake/y.parquet'"


def spans(said):
    out = []
    for s in said["spans"]: out += [s] + spans(s)
    return out


def open_ones(said): return [s for s in spans(said) if s["attributes"].get("iceblood.incomplete")]


def stop(sql, by, *options, wait=.7, **env):
    if os.path.exists(PATH): os.remove(PATH)
    mute.asked.clear()
    p = subprocess.Popen([binary, "--no-init", "--profile", "--profile-output", PATH, *options, sql], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**base, **env})
    if "s3://" in sql: mute.asked.wait(10)
    time.sleep(wait)
    t = time.time()
    p.send_signal(by)
    try: _, err = p.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        return -1, 10, {"spans": []}, p.communicate()[1]
    took = time.time() - t
    return p.returncode, took, json.loads(open(PATH).readlines()[-1]) if os.path.exists(PATH) else {"spans": []}, err


for what, sql, in_flight in (("a join that computes", LONG, ""), ("a sort", SORT, ""), ("a read that waits for the store", READ, "HEAD GET"), ("a write that waits for the store", WRITE, "PUT POST GET HEAD")):
    for by, code in ((signal.SIGINT, -2), (signal.SIGTERM, -15)):
        got, took, said, err = stop(sql, by)
        ones = open_ones(said)
        check(f"{what}, {by.name}: the signal itself ends the program after {took * 1000:.0f} ms", got == code and took < SOON, (got, took, err))
        check("  with a profile, marked as incomplete, that has what was running", said.get("incomplete") is True and len(ones) > 1 and said["spans"][0]["elapsed_ns"] > 5e8 and "incomplete" in err, (said, err))
        check("  whose spans end at the stop", all(s["start_ns"] + s["elapsed_ns"] <= said["spans"][0]["start_ns"] + said["spans"][0]["elapsed_ns"] + 5e6 for s in spans(said)), said)
        if in_flight: check("  and the request that has no answer", any(s["name"] in in_flight.split() for s in ones) and "without an answer yet" in err, (ones, err))

got, took, said, err = stop("select 1; " + LONG, signal.SIGTERM)
lines = [json.loads(x) for x in open(PATH)]
check("statements before it keep their lines", [x["incomplete"] for x in lines] == [False, True], lines) if got == -15 else check("two statements", False, err)

sink = Sink()
got, took, said, err = stop(LONG, signal.SIGTERM, OTEL_EXPORTER_OTLP_ENDPOINT=sink.url)
check(f"the trace leaves before the end, {took * 1000:.0f} ms", got == -15 and took < SOON and any(b"iceblood.incomplete" in b and b"57014" in b for _, _, b in sink.got), (got, took, len(sink.got)))
got, took, _, err = stop(LONG, signal.SIGINT, OTEL_EXPORTER_OTLP_ENDPOINT=mute.url)
check(f"a collector that hangs holds it up for {took:.1f} s", got == -2 and took < 1.6, (got, took, err))

# ---- As before ----
p = subprocess.run([binary, "--no-init", "--profile-output", PATH, "select error('no') from range(100000)"], capture_output=True, text=True, env=base)
said = json.load(open(PATH))
check("a statement that fails is incomplete too", p.returncode == 1 and said["incomplete"] and len(open_ones(said)) > 1, said)
p = subprocess.run([binary, "--no-init", "--profile-output", PATH, "select 1"], capture_output=True, text=True, env=base)
check("one that ends isn't", p.returncode == 0 and not open_ones(json.load(open(PATH))) and not json.load(open(PATH))["incomplete"])
p = subprocess.Popen([binary, "--no-init", "--profile"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=base)
time.sleep(.3); t = time.time(); p.send_signal(signal.SIGINT)
check("without a statement a signal ends the program at once", p.wait(5) == -2 and time.time() - t < SOON)
p = subprocess.Popen(["sh", "-c", f'trap "" INT; exec "{binary}" --no-init --profile "select count(*) from range(1000000000)"'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=base)
time.sleep(.2); p.send_signal(signal.SIGINT)
check("who starts it with SIGINT ignored has it ignored", p.wait(60) == 0, p.returncode)
p = subprocess.Popen([binary, "--no-init", LONG], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=base)
time.sleep(.3); p.send_signal(signal.SIGINT)
check("without a profile the signal itself ends it", p.wait(5) == -signal.SIGINT, p.returncode)

# ---- The shell ----
if os.path.exists(PATH): os.remove(PATH)
me, its = pty.openpty()
p = subprocess.Popen([binary, "--no-init", "--profile-output", PATH], stdin=its, stdout=its, stderr=its, env={**base, "TERM": "dumb"}, start_new_session=True)
seen = b""


def until(what, seconds=10):
    global seen
    end = time.time() + seconds
    while time.time() < end:
        if select.select([me], [], [], .05)[0]: seen += os.read(me, 65536)
        if what(): return True
    return False


until(lambda: b".help" in seen)
os.write(me, (LONG + ";\r").encode()); time.sleep(.7)
t = time.time(); p.send_signal(signal.SIGINT)
ok = until(lambda: os.path.exists(PATH) and os.path.getsize(PATH) > 0, 5)
took = time.time() - t
check(f"Ctrl-C in the shell: the profile is there after {took * 1000:.0f} ms", ok and took < SOON and open_ones(json.loads(open(PATH).readline())), seen[-500:])
check("  and the statement is interrupted", until(lambda: b"interrupted" in seen, 15), seen[-500:])
os.write(me, b"select 42 as still_here;\r")
ok = until(lambda: len(open(PATH).readlines()) == 2, 10)
check("  the shell goes on, with a line for each statement", ok and [json.loads(x)["incomplete"] for x in open(PATH)] == [True, False], open(PATH).read())
mute.asked.clear(); os.write(me, (READ + ";\r").encode()); mute.asked.wait(10); time.sleep(.3); seen = b""; t = time.time(); p.send_signal(signal.SIGINT)
check("  a statement that opens a file is interrupted at once", until(lambda: b"nterrupted" in seen, 5) and time.time() - t < SOON, seen[-500:])
ok = until(lambda: len(open(PATH).readlines()) == 3, SOON)
check("  a statement that waits for the store has its profile at once", ok and any(s["name"] in ("GET", "HEAD") for s in open_ones(json.loads(open(PATH).readlines()[-1]))), open(PATH).read()[-900:])
# A write has to hear what becomes of it.
mute.asked.clear(); os.write(me, (WRITE + ";\r").encode()); mute.asked.wait(10)
for _ in range(3): time.sleep(.2); p.send_signal(signal.SIGINT)
check("  the third Ctrl-C ends the shell", until(lambda: p.poll() is not None, 5) and p.returncode == 130, p.returncode)
if p.poll() is None: p.kill()

os.remove(PATH)
me, its = pty.openpty()
p = subprocess.Popen([binary, "--no-init", "--profile-output", PATH], stdin=its, stdout=its, stderr=its, env={**base, "TERM": "dumb"}, start_new_session=True)
time.sleep(.5); os.write(me, (LONG + ";\r").encode()); time.sleep(.7); t = time.time(); p.send_signal(signal.SIGTERM)
until(lambda: p.poll() is not None, 5)
check("SIGTERM ends the shell, with the profile of what runs", p.returncode == -15 and time.time() - t < SOON and len(open(PATH).readlines()) == 1, (p.returncode, seen[-500:]))
if p.poll() is None: p.kill()

# ---- The server ----
sink = Sink()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0)); at = s.getsockname()[1]
server = subprocess.Popen([binary, "serve", "--no-init", "--folder", "s3://lake", "--listen", f"127.0.0.1:{at}", "--queries", "2"], stderr=subprocess.PIPE, env={**base, "OTEL_EXPORTER_OTLP_ENDPOINT": sink.url, "OTEL_BSP_SCHEDULE_DELAY": "100"})
server.stderr.readline()


def ask(method, path, body=None, **headers):
    c = http.client.HTTPConnection("127.0.0.1", at, timeout=30)
    c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
    r = c.getresponse()
    return r.status, r.read()


ended = []


def quiet(sql, **headers):
    try: ended.append((ask("POST", "/v1/query", sql, **headers)[0], time.time()))
    except (OSError, http.client.HTTPException): pass


for name, sql in (("computes", LONG), ("waits", TABLE)):
    sink.got.clear(); mute.asked.clear(); ended.clear()
    threading.Thread(target=quiet, args=(sql,), kwargs=dict(Iceblood_Query_Id=name, Iceblood_Profile="1"), daemon=True).start()
    if sql == TABLE: mute.asked.wait(10)
    time.sleep(.7); t = time.time()
    gone, _ = ask("DELETE", f"/v1/query/{name}")
    status, body = ask("GET", f"/v1/query/{name}/profile")
    took = time.time() - t
    check(f"a query that {name} is cancelled in the server: its profile is there after {took * 1000:.0f} ms", gone == 204 and status == 200 and took < SOON and json.loads(body)["incomplete"] and len(open_ones(json.loads(body))) > 1, (gone, status, body[:300]))
    time.sleep(1)
    check("  and its client was answered at once", len(ended) == 1 and ended[0][0] == 499 and ended[0][1] - t < SOON, ended)
    check("  and its trace left", sum(b"57014" in b for _, _, b in sink.got) == 1, len(sink.got))
status, _ = ask("POST", "/v1/query", "select 1")
check("the server goes on", status == 200)
sink.got.clear()


threading.Thread(target=quiet, args=(LONG,), daemon=True).start()
time.sleep(1); server.send_signal(signal.SIGTERM); server.wait(); time.sleep(1.5)
check("SIGTERM to the server: the trace of the query that runs still leaves", any(b"57014" in b for _, _, b in sink.got), len(sink.got))
print("failed: " + ", ".join(failed) if failed else "all passed")
sys.exit(1 if failed else 0)
