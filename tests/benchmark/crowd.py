#!/usr/bin/env python3
"""Hundreds to thousands of clients on one server: what it answers, how long that takes, and above all how much memory it uses.

    crowd.py ENGINE LAKE CLIENTS.. [--iceblood PROGRAM] [--clickhouse PROGRAM] [--mix short] [--seconds 20] [options]

ENGINE is iceblood (`iceblood serve`), clickhouse (its server, over HTTP) or duckdb (one process with a cursor and a thread for each client, as it has no
server). LAKE is a directory for the tables, which PROGRAM makes when it is empty: `big` with --rows rows in 10 files and `small` with 1,000.

A client sends its next query once it has the answer. --mix says what they send:

    short       100 rows of `big` by a range of its sorted key, or one row of `small`
    hungry      groupings by as many keys as there are rows, a join of `big` with itself, and a sort of it
    short+N     short ones, while N more clients send hungry ones

`--new` opens a connection for each query. `--idle N` holds N more connections that never send, `--slow N` N that ask for all rows and read 64 KB/s,
`--leave N` N that send a hungry query and hang up after half a second, again and again.

A line for each number of clients: answers a second, latency, errors by their SQLSTATE, and the most memory at one time: private memory of all processes of
the server, with shared memory counted once, and what the machine had left. One in 50 answers is compared with the right one. Linux, needs pyarrow.
"""

import argparse
import collections
import glob
import json
import os
import pathlib
import random
import re
import resource
import select
import shlex
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("engine", choices=["iceblood", "clickhouse", "duckdb"])
ap.add_argument("lake")
ap.add_argument("clients", type=int, nargs="+")
ap.add_argument("--iceblood", default="iceblood")
ap.add_argument("--clickhouse", default="clickhouse")
ap.add_argument("--mix", default="short")
ap.add_argument("--rows", type=int, default=10_000_000)
ap.add_argument("--seconds", type=float, default=20)
ap.add_argument("--new", action="store_true")
ap.add_argument("--idle", type=int, default=0)
ap.add_argument("--slow", type=int, default=0)
ap.add_argument("--leave", type=int, default=0)
ap.add_argument("--options", default="", help="more options for `iceblood serve`, or settings for DuckDB as `name=value;..`")
ap.add_argument("--cpus", default="0-2", help="cores for the engine; the clients get the others")
ap.add_argument("--group", default="", help="a cgroup for the server, such as one with a memory limit: /sys/fs/cgroup/memory/box")
ap.add_argument("--trace", default="", help="a file for the memory at each moment")
a = ap.parse_args()
LAKE = pathlib.Path(a.lake).resolve()
for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"): os.environ.pop(name, None)
resource.setrlimit(resource.RLIMIT_NOFILE, (resource.getrlimit(resource.RLIMIT_NOFILE)[1],) * 2)
FILES = {"big": f"read_parquet('{LAKE}/big/data/**/*.parquet')", "small": f"read_parquet('{LAKE}/small/data/**/*.parquet')"}
if a.engine == "clickhouse": FILES = {t: f"file('{LAKE}/{t}/data/**/*.parquet', Parquet)" for t in ("big", "small")}
if a.engine == "iceblood": FILES = {"big": "big", "small": "small"}
HUNGRY = ["select count(*), sum(n) from (select k * 7 % {R} as g, count(*) as n, max(name) as m from {big} group by k * 7 % {R}) t",
          "select count(*), sum(x.v) from {big} x join {big} y on x.k = y.k + 1 and x.name <> y.name",
          "select max(r), sum(v) from (select v, row_number() over (order by name, v, k) as r from {big}) t"]


def short(rnd):
    k = rnd.randrange(a.rows - 100)
    if rnd.random() < .7: return f"select count(*) as n, sum(k) as s from {FILES['big']} where k between {k} and {k + 99}", (100, 100 * k + 4950)
    return f"select name from {FILES['small']} where id = {k % 1000}", (f"name {k % 1000}",)


def hungry(rnd): return rnd.choice(HUNGRY).format(R=a.rows, **FILES), None


def make():
    if (LAKE / "big").exists(): return
    LAKE.mkdir(parents=True, exist_ok=True)
    part = a.rows // 10
    made = ["create table small as select r::integer as id, 'name ' || r as name from range(1000) x(r)", "create table big (k bigint, v integer, name varchar)"]
    made += [f"insert into big select r::bigint, (r * 7919 % 1000)::integer, 'customer number ' || (r * 104729 % {a.rows}) from range({i * part}, {(i + 1) * part}) x(r) order by r" for i in range(10)]
    for sql in made: subprocess.run([a.iceblood, "--folder", LAKE, sql], check=True, stdout=subprocess.DEVNULL)


# ---- memory

def tree(pid):
    try: return [pid] + [x for t in os.listdir(f"/proc/{pid}/task") for c in open(f"/proc/{pid}/task/{t}/children").read().split() for x in tree(int(c))]
    except OSError: return []


def field(path, name): return next((int(line.split()[1]) for line in open(path) if line.startswith(name + ":")), 0) / 1000


class Watch(threading.Thread):
    """Looks at the server's memory four times a second."""
    def __init__(self, pid):
        super().__init__(daemon=True)
        self.pid, self.over, self.seen, self.shared0 = pid, False, [], field("/proc/meminfo", "Shmem")

    def look(self):
        private, threads, files, pids = 0, 0, 0, tree(self.pid)
        for p in pids:
            try:
                private += field(f"/proc/{p}/smaps_rollup", "Pss_Anon") + field(f"/proc/{p}/smaps_rollup", "SwapPss")
                threads += len(os.listdir(f"/proc/{p}/task"))
                if p == self.pid: files = len(os.listdir(f"/proc/{p}/fd"))
            except OSError: pass
        front = 0
        try: front = field(f"/proc/{self.pid}/smaps_rollup", "Pss_Anon")
        except OSError: pass
        return {"at": time.monotonic(), "private": private, "shared": max(0, field("/proc/meminfo", "Shmem") - self.shared0), "front": front, "processes": len(pids), "threads": threads, "fds": files, "left": field("/proc/meminfo", "MemAvailable")}

    def run(self):
        while not self.over:
            self.seen.append(self.look())
            if a.trace: print(json.dumps(self.seen[-1]), file=open(a.trace, "a"))
            time.sleep(.25)


# ---- clients over HTTP

class Client:
    def __init__(self, crowd, kind, seed):
        self.crowd, self.kind, self.rnd, self.sock = crowd, kind, random.Random(seed), None

    def begin(self):
        if self.sock is None:
            self.sock = socket.socket()
            self.sock.setblocking(False)
            self.sock.connect_ex(("127.0.0.1", self.crowd.port))
            self.crowd.at[self.sock.fileno()] = self
            self.crowd.poll.register(self.sock, select.EPOLLIN | select.EPOLLOUT)
            self.writing = True
        self.query, self.right = {"short": short, "hungry": hungry, "leave": hungry}.get(self.kind, lambda _: (f"select k, v, name from {FILES['big']}", None))(self.rnd)
        body = (self.query + (" format ArrowStream" if a.engine == "clickhouse" else "")).encode()
        self.out = f"POST {self.crowd.path} HTTP/1.1\r\nHost: localhost\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body
        self.got, self.head, self.need, self.start = bytearray(), None, None, time.monotonic()
        if self.kind == "leave": self.crowd.later.append((self.start + .5, self))
        if not self.writing: self.send()

    def send(self):
        try: self.out = self.out[self.sock.send(self.out):]
        except BlockingIOError: pass
        except OSError as e: return self.end(type(e).__name__)
        want = bool(self.out)
        if want != self.writing: self.crowd.poll.modify(self.sock, select.EPOLLIN | (select.EPOLLOUT if want else 0))
        self.writing = want

    def drop(self):
        if self.sock is None: return
        self.crowd.at.pop(self.sock.fileno(), None)
        self.sock.close()
        self.sock = None

    def receive(self):
        if self.kind == "slow": self.crowd.later.append((time.monotonic() + 1, self)); self.crowd.poll.modify(self.sock, 0)
        try: x = self.sock.recv(65536)
        except BlockingIOError: return
        except OSError as e: return self.end(type(e).__name__)
        if not x: return self.end("closed after a part" if self.got else "closed")
        if self.kind == "slow": self.crowd.slow_bytes += len(x); return
        self.got += x
        if self.head is None and (i := self.got.find(b"\r\n\r\n")) >= 0:
            self.head = bytes(self.got[:i]).lower()
            del self.got[:i + 4]
            m = re.search(rb"content-length: (\d+)", self.head)
            self.need = int(m[1]) if m else None
        if self.head is not None and (len(self.got) >= self.need if self.need is not None else self.got.endswith(b"0\r\n\r\n")): self.end("ok" if b" 200 " in self.head.split(b"\r\n")[0] else "error")

    def body(self):
        if self.need is not None: return bytes(self.got)
        out, i = b"", 0
        while (j := self.got.find(b"\r\n", i)) >= 0 and (n := int(self.got[i:j].split(b";")[0], 16)): out, i = out + self.got[j + 2:j + 2 + n], j + 4 + n
        return bytes(out)

    def end(self, how):
        now = time.monotonic()
        if how == "error":
            text = self.body()
            how = f"{self.head.split()[1].decode()} " + (json.loads(text)["error"]["sqlstate"] if a.engine == "iceblood" else (re.search(rb"Code: \d+", text) or [b"?"])[0].decode())
            self.crowd.said[how] = text[:300].decode(errors="replace")
        if how == "ok" and self.right and self.rnd.random() < .02:
            import pyarrow as pa
            t = pa.ipc.open_stream(self.body()).read_all()
            if tuple(x[0].as_py() for x in t.columns) != self.right: how = "WRONG"
        self.crowd.told(self.kind, how, now, now - self.start)
        if a.new or not how == "ok" or b"connection: close" in (self.head or b""): self.drop()
        if how.startswith(("closed", "Conn", "503")): self.crowd.later.append((now + .1, self))
        elif now < self.crowd.until: self.begin()


class Crowd:
    def __init__(self, port, path, n):
        self.port, self.path, self.at, self.poll, self.later, self.slow_bytes = port, path, {}, select.epoll(), [], 0
        self.tally, self.times, self.said, self.from_, self.until = collections.Counter(), collections.defaultdict(list), {}, 0, 0
        kinds = [("short", n)] if a.mix == "short" else [("hungry", n)] if a.mix == "hungry" else [("short", n), ("hungry", int(a.mix.split("+")[1]))]
        self.all = [Client(self, kind, i * 1000 + len(kind)) for kind, m in kinds + [("slow", a.slow), ("leave", a.leave)] for i in range(m)]

    def told(self, kind, how, now, took):
        if not self.from_ <= now <= self.until: return
        self.tally[kind, how] += 1
        if how == "ok": self.times[kind].append(took * 1000)

    def run(self, warm, seconds):
        start = time.monotonic()
        self.from_, self.until = start + warm, start + warm + seconds
        idle = []
        for _ in range(a.idle):
            s = socket.socket()
            s.connect(("127.0.0.1", self.port))
            idle.append(s)
        todo = list(self.all)
        while (now := time.monotonic()) < self.until:
            # 200 connections at once, as a listener's queue has an end.
            for c in todo[:200]: c.begin()
            del todo[:200]
            for fd, e in self.poll.poll(.02):
                c = self.at.get(fd)
                if c is None: continue
                if e & select.EPOLLOUT and c.out: c.send()
                if c.sock is not None and e & (select.EPOLLIN | select.EPOLLHUP | select.EPOLLERR): c.receive()
            due, self.later = [c for t, c in self.later if t <= now], [x for x in self.later if x[0] > now]
            for c in due:
                if c.kind == "slow" and c.sock: self.poll.modify(c.sock, select.EPOLLIN)
                elif c.kind == "leave":
                    if c.sock: self.told("leave", "left", now, 0)
                    c.drop()
                    c.begin()
                elif c.sock is None: c.begin()
        still = sum(1 for c in self.all if c.kind != "slow" and c.sock is not None and now - c.start > min(seconds, 10))
        dead = 0
        for s in idle:
            s.setblocking(False)
            try: dead += s.recv(1) == b""
            except BlockingIOError: pass
            except OSError: dead += 1
            s.close()
        for c in self.all: c.drop()
        return still, dead


# ---- DuckDB

DUCK = r"""
import sys, json, time, random, threading, collections, duckdb
exec(sys.stdin.read())
"""
DUCK_BODY = r'''
con = duckdb.connect()
for x in OPTIONS.split(";"):
    if x: con.execute("set " + x.replace("=", " = ", 1))
con.execute("set parquet_metadata_cache = true")
threading.stack_size(1 << 20)
tally, times, said = collections.Counter(), collections.defaultdict(list), {}
begun = time.monotonic(); start, until = begun + WARM, begun + WARM + SECONDS
def go(kind, seed):
    rnd, cur = random.Random(seed), con.cursor()
    while (t := time.monotonic()) < until:
        k = rnd.randrange(ROWS - 100)
        q = rnd.choice(HUNGRY) if kind == "hungry" else f"select count(*) as n, sum(k) as s from {BIG} where k between {k} and {k + 99}" if rnd.random() < .7 else f"select name from {SMALL} where id = {k % 1000}"
        try: cur.execute(q).fetchall(); how = "ok"
        except Exception as e: how = type(e).__name__; said[how] = str(e)[:300]
        now = time.monotonic()
        if start <= now <= until:
            tally[kind, how] += 1
            if how == "ok": times[kind].append((now - t) * 1000)
all = [threading.Thread(target=go, args=(kind, i * 1000 + len(kind)), daemon=True) for kind, n in KINDS for i in range(n)]
for t in all: t.start()
while time.monotonic() < until + .2: time.sleep(.1)
import os
print(json.dumps([[[*k, v] for k, v in tally.items()], times, said]), flush=True); os._exit(0)
'''


def in_duckdb(n):
    kinds = [("short", n)] if a.mix == "short" else [("hungry", n)] if a.mix == "hungry" else [("short", n), ("hungry", int(a.mix.split("+")[1]))]
    values = {"OPTIONS": a.options, "WARM": WARM, "SECONDS": a.seconds, "ROWS": a.rows, "HUNGRY": [q.format(R=a.rows, **FILES) for q in HUNGRY], "BIG": FILES["big"], "SMALL": FILES["small"], "KINDS": kinds}
    spill = tempfile.TemporaryDirectory(prefix="crowd-", ignore_cleanup_errors=True)
    p = subprocess.Popen(["taskset", "-c", a.cpus, sys.executable, "-c", DUCK], cwd=spill.name, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    w = Watch(p.pid)
    w.start()
    said = p.communicate("".join(f"{k} = {v!r}\n" for k, v in values.items()) + DUCK_BODY)[0]
    w.over = True
    if not said: return report(n, w, collections.Counter({("all", f"process ended with {p.returncode}"): 1}), {}, {}, 0, 0)
    tally, times, why = json.loads(said)
    report(n, w, collections.Counter({(k, how): v for k, how, v in tally}), times, why, 0, 0)


# ---- the rest

def report(n, w, tally, times, said, still, dead, note=""):
    top = max(w.seen, key=lambda x: x["private"] + x["shared"])
    line = [f"{a.engine} {a.mix}{' new' if a.new else ''} {n:>5} clients"]
    for kind in ("short", "hungry"):
        t = sorted(times.get(kind, []))
        if any(k == kind for k, _ in tally): line.append(f"{kind} {len(t) / a.seconds:.1f}/s" + (f" p50 {t[len(t) // 2]:.0f} p99 {t[int(len(t) * .99)]:.0f} max {t[-1]:.0f} ms" if t else ""))
    line.append("most memory MB %.0f = private %.0f + shared %.0f, front %.0f" % (top["private"] + top["shared"], top["private"], top["shared"], max(x["front"] for x in w.seen)))
    line.append("least left %.0f" % min(x["left"] for x in w.seen))
    line.append("processes %d threads %d fds %d" % tuple(max(x[k] for x in w.seen) for k in ("processes", "threads", "fds")))
    bad = {f"{k} {how}": v for (k, how), v in sorted(tally.items()) if how not in ("ok", "left")}
    if bad: line.append(f"NOT OK {bad}")
    if still: line.append(f"{still} clients without an answer for 10 s")
    if dead: line.append(f"{dead} of {a.idle} idle connections closed")
    print("; ".join(line) + note, flush=True)
    for how, text in said.items(): print(f"    {how}: {text}", flush=True)


def kills(): return next(int(x.split()[1]) for x in open("/proc/vmstat") if x.startswith("oom_kill "))


def free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def started(folder, port):
    if a.engine == "iceblood": args = [a.iceblood, "serve", "--listen", f"127.0.0.1:{port}", "--no-init", "--folder", str(LAKE), "--temp", folder, *shlex.split(a.options)]
    else:
        os.symlink(LAKE, folder + "/lake")
        args = [a.clickhouse, "server", "--", f"--http_port={port}", f"--tcp_port={free()}", f"--mysql_port=0", f"--path={folder}/", f"--user_files_path=/", "--listen_host=127.0.0.1", "--logger.level=error", "--logger.console=1", *shlex.split(a.options)]
    log = open(folder + "/log", "w")
    box = ["sh", "-c", f"echo $$ > {shlex.quote(a.group)}/cgroup.procs; exec \"$@\"", "sh"] if a.group else []
    p = subprocess.Popen([*box, "taskset", "-c", a.cpus, *args], cwd=folder, stdout=log, stderr=log)
    for _ in range(300):
        try: socket.create_connection(("127.0.0.1", port), 1).close()
        except OSError: time.sleep(.1)
        else: return p
        if p.poll() is not None: break
    sys.exit("the server doesn't start: " + open(folder + "/log").read()[-2000:])


WARM = 3 if a.mix == "short" else 5
make()
mine = os.sched_getaffinity(0)
low, _, high = a.cpus.partition("-")
taken = set(range(int(low), int(high or low) + 1))
if mine - taken: os.sched_setaffinity(0, mine - taken)
for n in a.clients:
    if a.engine == "duckdb":
        in_duckdb(n)
        continue
    with tempfile.TemporaryDirectory(prefix="crowd-", ignore_cleanup_errors=True) as folder:
        port, killed = free(), kills()
        p = started(folder, port)
        w = Watch(p.pid)
        w.start()
        crowd = Crowd(port, "/v1/query" if a.engine == "iceblood" else "/", n)
        still, dead = crowd.run(WARM, a.seconds)
        w.over = True
        w.join()
        note = "" if p.poll() is None else f"; THE SERVER ENDED WITH {p.returncode}"
        if kills() > killed: note += f"; THE KERNEL KILLED {kills() - killed} PROCESSES"
        if a.slow: note += f"; slow clients read {crowd.slow_bytes / a.seconds / 1e6:.1f} MB/s"
        report(n, w, crowd.tally, crowd.times, crowd.said, still, dead, note)
        if a.engine == "iceblood" and p.poll() is None:
            time.sleep(3)
            x = w.look()
            print(f"    3 s after: private {x['private']:.0f}, front {x['front']:.0f}, shared {x['shared']:.0f} MB, processes {x['processes']}, fds {x['fds']}", flush=True)
        p.terminate()
        try: p.wait(20)
        except subprocess.TimeoutExpired: p.kill()
