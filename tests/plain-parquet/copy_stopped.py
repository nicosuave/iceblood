"""COPY that a signal, Ctrl-C in the shell or a full disk ends halfway.

    copy_stopped.py ICEBLOOD [SMALL]     SMALL is a directory on a disk with 10 to 50 MB of room, which root gets without

There may be no file under the final name, unless one was there, which has to be as it was, and no temporary file, neither beside it nor
of what was spilled.
"""
import os, pty, select, shutil, signal, subprocess, sys, tempfile, time
import duckdb

ICE, W = os.path.abspath(sys.argv[1]), tempfile.mkdtemp(prefix="copy-stopped-")
bad = 0
SMALL, mounted = (sys.argv[2], False) if len(sys.argv) > 2 else (f"{W}/small", True)
if mounted:
    os.makedirs(SMALL)
    mounted = subprocess.run(["mount", "-t", "tmpfs", "-o", "size=20m", "tmpfs", SMALL]).returncode == 0
    if not mounted: SMALL = None
SRC = f"{W}/src.parquet"
duckdb.execute(f"copy (select x, md5(x::varchar) a, md5((x * 7)::varchar) b, x % 10 g from range(20000000) t(x)) to '{SRC}'")
SHAPES = {"streamed": (f"select * from '{SRC}'", "(format parquet)", []), "joined": (f"select a.*, b.a c from '{SRC}' a left join (select x * 3 x, a from '{SRC}') b on a.x = b.x", "(format parquet)", []),
          "sorted, spilled": (f"select * from '{SRC}' order by a", "(format parquet)", ["--memory", "700"]), "in directories": (f"select * from '{SRC}'", "(format parquet, partition_by (g))", ["--memory", "700"]),
          "CSV": (f"select * from '{SRC}'", "(format csv)", []), "many files": (f"select * from '{SRC}'", "(format parquet, per_thread_output)", [])}


def check(what, ok, more=""):
    global bad
    bad += not ok
    print(("ok   " if ok else "BAD  ") + what + ("" if ok else f"  {more}"), flush=True)


def files(d): return sorted(os.path.relpath(os.path.join(at, f), d) for at, _, fs in os.walk(d) for f in fs)


def fresh(place, there):
    out, temp = tempfile.mkdtemp(dir=place), tempfile.mkdtemp(dir=W)
    if there: open(f"{out}/x", "wb").write(b"as before")
    return out, temp


def after(what, out, temp, there):
    left = [f for f in files(out) if not (there and f == "x")]
    check(f"{what}: nothing beside the target", not left, left[:5])
    if there: check(f"{what}: the file that was there", os.path.exists(f"{out}/x") and open(f"{out}/x", "rb").read() == b"as before")
    left = files(temp)
    check(f"{what}: nothing spilled is left", not left, left[:5])
    shutil.rmtree(out); shutil.rmtree(temp)


def busy(out, temp, p, wait):
    """Waits until something is on its way to a file, and `wait` seconds more."""
    end = time.time() + 30
    while time.time() < end and p.poll() is None and not [f for f in files(out) if f != "x"] and not files(temp): time.sleep(.005)
    time.sleep(wait)


for name, (q, options, more) in SHAPES.items():
    many = name in ("in directories", "many files")
    for by, wait in ((signal.SIGINT, .05), (signal.SIGTERM, .3), (signal.SIGHUP, .1)):
        for extra in ([], ["--profile"])[:1 if by == signal.SIGHUP else 2]:
            there = not many and by == signal.SIGINT
            out, temp = fresh(W, there)
            p = subprocess.Popen([ICE, "--no-init", "--temp", temp, *more, *extra, f"copy ({q}) to '{out}/x' {options}"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            busy(out, temp, p, wait)
            early = p.poll() is None
            p.send_signal(by); t = time.time(); p.communicate(timeout=60)
            what = f"{name}, {by.name}{' with a profile' if extra else ''}"
            check(f"{what}: ends in {time.time() - t:.2f} s", early and p.returncode == -by and time.time() - t < 2, (early, p.returncode))
            after(what, out, temp, there)
    # The shell
    there = not many
    out, temp = fresh(W, there)
    me, its = pty.openpty()
    p = subprocess.Popen([ICE, "--no-init", "--temp", temp, *more], stdin=its, stdout=its, stderr=its, env={**os.environ, "TERM": "dumb"}, start_new_session=True)
    seen = b""

    def until(what, seconds):
        global seen
        end = time.time() + seconds
        while time.time() < end:
            if select.select([me], [], [], .02)[0]: seen += os.read(me, 65536)
            if what in seen: return True
        return False

    until(b"iceblood> ", 5)  # what is typed before the prompt is there is lost
    os.write(me, f"copy ({q}) to '{out}/x' {options};\r".encode())
    busy(out, temp, p, .2); seen = b""
    p.send_signal(signal.SIGINT); t = time.time()
    check(f"{name}, Ctrl-C in the shell: interrupted", until(b"nterrupted", 20), seen[-300:]); print(f"     after {time.time() - t:.2f} s")
    after(f"{name}, Ctrl-C in the shell", out, temp, there)
    p.kill(); p.wait(); os.close(me); os.close(its)
    if not SMALL: continue
    # A full disk, for the file and for what is spilled
    out, temp = fresh(SMALL, there)
    p = subprocess.run([ICE, "--no-init", "--temp", temp, *more, f"copy ({q}) to '{out}/x' {options}"], capture_output=True, text=True)
    check(f"{name}, full disk: an error that says so", p.returncode == 1 and ("no space" in p.stderr.lower() or "disk is full" in p.stderr.lower()), (p.returncode, p.stderr[-300:]))
    after(f"{name}, full disk", out, temp, there)
    # What goes into directories waits in memory
    if "--memory" in more and name != "in directories":
        out, temp = fresh(W, there)
        os.rmdir(temp); temp = tempfile.mkdtemp(dir=SMALL)
        p = subprocess.run([ICE, "--no-init", "--temp", temp, *more, f"copy ({q}) to '{out}/x' {options}"], capture_output=True, text=True)
        check(f"{name}, full disk for what is spilled: an error that says so", p.returncode == 1 and ("no space" in p.stderr.lower() or "disk is full" in p.stderr.lower()), (p.returncode, p.stderr[-300:]))
        after(f"{name}, full disk for what is spilled", out, temp, there)
if mounted: subprocess.run(["umount", SMALL])
shutil.rmtree(W)
print(f"{bad} wrong")
sys.exit(bad > 0)
