"""Queries whose reader closes the pipe before it has all rows, as `head` does.

    closed_pipe.py ICEBLOOD

The command ends like any other whose output nobody reads: by SIGPIPE, and without a message. No temporary file stays, the statements after that one
don't run, and a transaction that is open is rolled back.
"""
import os, shutil, signal, subprocess, sys, tempfile

ICE, W = os.path.abspath(sys.argv[1]), tempfile.mkdtemp(prefix="closed-pipe-")
bad = 0
ROWS = "select x, md5(x::varchar) a, md5((x * 7)::varchar) b from range(1500000) t(x)"
SPILLED = f"select * from ({ROWS}) order by a"


def check(what, ok, more=""):
    global bad
    bad += not ok
    print(("ok   " if ok else "BAD  ") + what + ("" if ok else f"  {more}"), flush=True)


def files(d): return sorted(os.path.relpath(os.path.join(at, f), d) for at, ds, fs in os.walk(d) for f in ds + fs)


def run(what, args, text=None, ends=-signal.SIGPIPE, says="", **how):
    """Reads a little of what it prints, and leaves."""
    temp = tempfile.mkdtemp(dir=W)
    p = subprocess.Popen([ICE, "--no-init", "--temp", temp, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **how)
    if text: p.stdin.write(text.encode())
    p.stdin.close()
    some = p.stdout.read(4000)
    p.stdout.close()
    said = "".join(l for l in p.stderr.read().decode().splitlines(True) if not l.startswith("time_us="))
    p.wait(60)
    check(f"{what}: some rows came", len(some) == 4000, (some[-200:], said[-300:]))
    check(f"{what}: ends as it should", p.returncode == ends, (p.returncode, said[-300:]))
    check(f"{what}: says {'that' if says else 'nothing'}", said.strip() == says, said[-300:])
    check(f"{what}: nothing is left", not files(temp), files(temp)[:5])


for mode in ("csv", "jsonlines"): run(f"spilled, {mode}", ["--memory", "60", "--mode", mode, SPILLED])
run("in memory", [ROWS])
# A parent that ignores the signal, as Python does unless told otherwise, gets the code that a shell shows for it.
run("with the signal ignored", ["--memory", "60", SPILLED], ends=128 + signal.SIGPIPE, restore_signals=False)

WH = f"{W}/tables"
os.makedirs(WH)
made = subprocess.run([ICE, "--no-init", "--folder", WH, "create table t as select 1 i"], capture_output=True, text=True)
check("a table to write to", made.returncode == 0, made.stderr[-300:])


def rows(): return subprocess.run([ICE, "--no-init", "--folder", WH, "select count(*) n from t"], capture_output=True, text=True).stdout.split()[-1]


more = f"{SPILLED}; insert into t values (2);"
run("statements after it", ["--folder", WH, "--memory", "60", more])
run("a script from a pipe", ["--folder", WH, "--memory", "60"], more)
run("a script that goes on after errors", ["--folder", WH, "--memory", "60"], f".bail off\n{more}")
run("a script that is echoed", ["--folder", WH, "--memory", "60"], f".bail off\n.echo on\n{more}")
run("in a transaction", ["--folder", WH, "--memory", "60", f"begin; insert into t values (2); {SPILLED}; commit"], says="the transaction was rolled back, as it had no COMMIT")
check("none of them ran", rows() == "1", rows())
shutil.rmtree(W)
print(f"{bad} wrong")
sys.exit(bad > 0)
