"""Times small writes to a table with many files and snapshots, in iceblood and in DuckDB, through one Iceberg REST catalog.

    small.py ICEBLOOD --store S3SIM_URL [--only ENGINE] [--steps WORD] [--files N] [--rounds N] [--ms N] [--format N]
             [--writers N,N,.. [--seconds N]]

The catalog is that of speed_catalog.sh. Requests to it go through a proxy in this process, which counts them and answers N
milliseconds late (--ms, 30), as the store does. iceblood makes a table for each engine with the same statements: 200
commits, --files (2000) data files, 50 partitions. Then both run the same statements, each several times, in a session that stays open (for
iceblood a server), and iceblood also in a process of its own for each. Printed are medians, for each statement: seconds, requests to the catalog, GETs
and PUTs to the store, and how many round trips one after the other the time is worth, going by a run without latency.
At the end all tables must have the same rows.

--writers measures something else: that many writers at once, each in a session of its own, for --seconds. They insert a row, update
a row of their own, all update the same row, or delete rows of their own from a file that all share. At last,
one updates a few of 5 million rows, which takes a second to find them, while the others each delete a row of the same files every half second. A statement that fails is sent again, as an application would. Printed
are commits a second, the median and the slowest statement with its repetitions, and how many had to be sent again. Then every row must be there once, and
every row must have been updated as often as that was reported to have worked.
"""
import argparse, atexit, http.client, json, os, socket, statistics, subprocess, tempfile, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from duckdb_ext_dir import connect

a = argparse.ArgumentParser()
a.add_argument("ice"); a.add_argument("--store", required=True); a.add_argument("--only"); a.add_argument("--steps", default="")
a.add_argument("--files", type=int, default=2000); a.add_argument("--rounds", type=int, default=5); a.add_argument("--ms", type=float, default=30); a.add_argument("--format", type=int, default=2)
a.add_argument("--writers"); a.add_argument("--seconds", type=float, default=15)
a = a.parse_args()
BACK = os.environ.get("POLARIS", "http://127.0.0.1:8191/api/catalog")
SCOPE = "PRINCIPAL_ROLE:ALL"
asked, delay, lock = [], 0.0, threading.Lock()


class Proxy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    # Otherwise the headers and the body of an answer wait for each other.
    wbufsize = 1 << 16
    disable_nagle_algorithm = True

    def log_message(self, *_): pass

    def go(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        with lock: asked.append(self.command + " " + self.path.split("?")[0].split("/v1/")[-1])
        time.sleep(delay)
        to = urlsplit(BACK)
        c = http.client.HTTPConnection(to.hostname, to.port, timeout=60)
        c.request(self.command, self.path, body, {k: v for k, v in self.headers.items() if k.lower() not in ("host", "connection")})
        r = c.getresponse(); data = r.read(); c.close()
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ("transfer-encoding", "content-length", "connection"): self.send_header(k, v)
        self.send_header("Content-Length", str(len(data))); self.end_headers()
        if self.command != "HEAD": self.wfile.write(data)
        self.wfile.flush()

    do_GET = do_POST = do_DELETE = do_HEAD = do_PUT = go


front = ThreadingHTTPServer(("127.0.0.1", 0), Proxy); front.daemon_threads = True
threading.Thread(target=front.serve_forever, daemon=True).start()
URI = f"http://127.0.0.1:{front.server_port}{urlsplit(BACK).path}"


def store(what, method="POST"):
    return urllib.request.urlopen(urllib.request.Request(f"{a.store}/_sim/{what}", method=method, data=b"" if method == "POST" else None)).read()


def latency(ms):
    global delay
    delay = ms / 1000
    store(f"set?latency-us={int(ms * 1000)}")


def token():
    b = f"grant_type=client_credentials&client_id=root&client_secret=s3cr3t&scope={SCOPE}".encode()
    return json.load(urllib.request.urlopen(f"{BACK}/v1/oauth/tokens", b))["access_token"]


init = tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False)
init.write(f"create secret (type iceberg, client_id 'root', client_secret 's3cr3t', oauth2_scope '{SCOPE}');\nattach 'lake' as c (type iceberg, uri '{URI}', access_delegation_mode 'none');\n"); init.close()


class Process:
    """iceblood, a process for each statement."""
    name, table = "iceblood, new process", "process"

    def run(s, sql):
        p = subprocess.run([a.ice, "--init", init.name, sql], capture_output=True, text=True)
        if p.returncode: raise RuntimeError(p.stderr.strip()[-600:])
        return [tuple(x.split(",")) for x in p.stdout.splitlines()[1:]]


class Session:
    """iceblood as a server, which one client sends statements to."""
    name, table = "iceblood", "iceblood"

    def __init__(s):
        with socket.socket() as x: x.bind(("127.0.0.1", 0)); s.port = x.getsockname()[1]
        s.p = subprocess.Popen([a.ice, "serve", "--listen", f"127.0.0.1:{s.port}", "--init", init.name, "--allow-writes", "--queries", "1", "--memory", "1000"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        atexit.register(s.p.terminate)
        for _ in range(100):
            try: s.run("select 1"); break
            except OSError: time.sleep(.1)

    def close(s): s.p.terminate(); s.p.wait()

    def run(s, sql):
        c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=600)
        c.request("POST", "/v1/query", sql.encode()); r = c.getresponse(); data = r.read(); c.close()
        if r.status != 200: raise RuntimeError(data.decode(errors="replace")[-600:])


class Duck:
    name, table = "duckdb", "duckdb"

    def __init__(s):
        s.db = connect(); s.db.execute("load httpfs")
        s.db.execute("create secret (type s3, key_id 'test', secret 'test', region 'us-east-1', endpoint '" + a.store.split("//")[1] + "', url_style 'path', use_ssl false)")
        s.db.execute(f"attach 'lake' as c (type iceberg, endpoint '{URI}', token '{token()}', access_delegation_mode 'none')")

    def close(s): s.db.close()
    def run(s, sql): return s.db.execute(sql).fetchall()


NEW = 10_000_000
ROWS = 5_000_000
ROW = "select {0} + i as id, {1} as p, i * 7 % 1000 as v, 'new ' || i as note from range({2}) r(i)"
# {n} is another number each time.
STEPS = [
    ("insert 1 row", lambda n: f"insert into {{t}} values ({NEW + n}, {n % 50}, 1, 'one')"),
    ("insert 100 rows", lambda n: "insert into {t} " + ROW.format(NEW + 1000 * n, "i % 50", 100)),
    ("insert 10,000 rows", lambda n: "insert into {t} " + ROW.format(NEW * 2 + 100_000 * n, "i % 50", 10_000)),
    ("delete 1 row, by partition", lambda n: f"delete from {{t}} where p = {n % 10 * 5} and id = {n}"),
    ("delete 1 row, by id", lambda n: f"delete from {{t}} where id = {5000 + n}"),
    ("update 1 row, by id", lambda n: f"update {{t}} set v = v + 1 where id = {20_000 + n}"),
    ("update 100 rows, by partition", lambda n: f"update {{t}} set v = v + 1 where p = {n % 50} and id >= {100_000 + 5000 * n} and id < {105_000 + 5000 * n}"),
    ("merge 100 rows, half new", lambda n: "merge into {t} t using (select case when i % 2 = 0 then " + f"{400_000 + 7 * n} + i * 50 else {NEW * 5 + 1000 * n} + i end as id, {n % 50} as p, i as v from range(100) r(i)) s on t.id = s.id when matched then update set v = s.v when not matched then insert (id, p, v) values (s.id, s.p, s.v)"),
    ("select 1 row, by id", lambda n: f"select v, note from {{t}} where id = {30_000 + n}"),
    ("select count(*)", lambda n: "select count(*) from {t}"),
]


def build(t):
    commits, per = 200, max(a.files // 200, 1)
    s = Session()
    s.run(f"create or replace table {t} (id bigint, p int, v bigint, note varchar) partitioned by (p) with ('format-version' = '{a.format}')")
    rows = 1_000_000 // commits
    for k in range(commits):
        parts = f"(i % {per} * {50 // min(per, 50)} + {k}) % 50"
        s.run(f"insert into {t} select {k * rows} + i, {parts}, i * 7 % 1000, 'note ' || i % 100 from range({rows}) r(i)")
    s.close()


def measure(e, step, first):
    """Seconds, catalog requests, GETs, PUTs: medians."""
    out = []
    for k in range(a.rounds):
        sql = step(first + k).format(t=f"c.small.{e.table}")
        store("reset"); asked.clear(); t = time.time()
        e.run(sql)
        took = time.time() - t; c = json.loads(store("stats", "GET"))
        out.append((took, len(asked), c.get("gets", 0) + c.get("heads", 0), c.get("writes", 0)))
    if os.environ.get("SHOW"): print("   ", e.name, *asked, {k: v for k, v in c.items() if v})
    return [statistics.median(x) for x in zip(*out)]


def race(e, kind, writers):
    """What `writers` sessions of engine `e` get done together, and whether the table agrees."""
    t = f"c.small.race_{e.table}"
    latency(0)
    shared = kind in ("shared file", "long")
    one.run(f"create or replace table {t} (id bigint, p int, v bigint) {'' if shared else 'partitioned by (p)'} with ('format-version' = '{a.format}')")
    # A file for each row, in a partition for each writer.
    one.run(f"insert into {t} select i, i, 0 from range({ROWS if kind == "long" else writers * 1000 if shared else writers}) r(i)")
    each, done, again, took, errors = [type(e)() for _ in range(writers)], [0] * writers, [0] * writers, [], {}
    for x in each: x.run(f"select count(*) from {t}")
    latency(a.ms); start = time.time()

    def work(w):
        while time.time() - start < a.seconds:
            sql = {"insert": f"insert into {t} values ({1000 + w * 1_000_000 + done[w]}, {w}, 0)",
                   "own row": f"update {t} set v = v + 1 where id = {w}", "shared file": f"delete from {t} where id = {w + writers * (done[w] + 1)}",
                   # The first writer looks at every row, and the others take out some that it leaves alone.
                   "long": f"update {t} set v = v + 1 where md5(cast(id as varchar)) like '0000%'" if w == 0 else f"delete from {t} where id = {w + writers * (done[w] + 1)} and md5(cast(id as varchar)) not like '0000%'", "same row": f"update {t} set v = v + 1 where id = 0"}[kind]
            began = time.time()
            while True:
                try: each[w].run(sql); break
                except Exception as x:
                    with lock: errors[str(x)[:300]] = errors.get(str(x)[:300], 0) + 1
                    again[w] += 1
                    if time.time() - start > a.seconds * 3: return
            took.append(time.time() - began); done[w] += 1
            if kind == "long" and w > 0: time.sleep(.5)

    ts = [threading.Thread(target=work, args=(w,)) for w in range(writers)]
    for x in ts: x.start()
    for x in ts: x.join()
    all_in = time.time() - start; latency(0)
    for x in each: x.close()
    n = sum(done)
    if kind == "insert": good = [tuple(map(int, x)) for x in one.run(f"select count(*), count(distinct id) from {t}")] == [(n + writers,) * 2]
    elif kind == "long":
        good = [int(x) for x in one.run(f"select sum(v) from {t}")[0]] == [done[0] * int(one.run(f"select count(*) from range({ROWS}) r(i) where md5(cast(i as varchar)) like '0000%'")[0][0])]
        print(f"{e.name}: {done[0]} long statements, {n - done[0]} short ones", end="; ")
    elif shared: good = [tuple(map(int, x)) for x in one.run(f"select count(*), count(distinct id) from {t}")] == [(writers * 1000 - n,) * 2]
    else: good = [int(x[0]) for x in one.run(f"select v from {t} order by id")] == ([n] + [0] * (writers - 1) if kind == "same row" else done)
    print(f"{kind:11} {writers:3} writers {e.name:9} {n / all_in:6.1f} commits/s  median {statistics.median(took):6.2f} s  slowest {max(took):6.2f} s  sent again {sum(again):4}  {'rows agree' if good else 'WRONG ROWS'}", flush=True)
    if os.environ.get("SHOW"): print("   ", errors)


latency(0)
one = Process()
one.run("drop schema if exists c.small cascade"); one.run("create schema c.small")
if a.writers:
    for kind in ("insert", "own row", "same row", "shared file", "long"):
        if a.steps not in kind: continue
        for w in map(int, a.writers.split(",")):
            for e in (Session, Duck):
                if a.only in (None, e.name): race(e.__new__(e), kind, w)
    raise SystemExit
engines = [e for e in (Session(), one, Duck()) if a.only in (None, e.name)]
for e in engines: build(f"c.small.{e.table}")
print("files and snapshots:", *one.run(f"select (select count(*) from c.small.{e.table}.files), (select count(*) from c.small.{e.table}.snapshots)")[0])
print(f"{'':31}" + "".join(f"{e.name:>24}: s  catalog gets puts depth" for e in engines))
n = 0
for what, step in STEPS:
    if a.steps not in what: continue
    line = f"{what:31}"
    for e in engines:
        try:
            latency(0); base = measure(e, step, n)[0]
            latency(a.ms); took, asks, gets, puts = measure(e, step, n + a.rounds)
            line += f"{took:26.3f} {asks:8.0f} {gets:4.0f} {puts:4.0f} {(took - base) / (a.ms / 1000):5.1f}"
        except Exception as x: line += "  failed " + str(x).replace("\n", " ")[:200]
    n += a.rounds * 2
    print(line, flush=True)
latency(0)
sums = {e.table: one.run(f"select count(*), sum(id), sum(p), sum(v), sum(id % 1000 * v), count(note) from c.small.{e.table}") for e in engines}
print("same rows" if len(set(map(str, sums.values()))) == 1 else f"DIFFERENT: {sums}")
