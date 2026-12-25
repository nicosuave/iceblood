"""crashed.py ICEBLOOD: a client hears at once that the engine with its query crashed, although Linux could write a core dump first.
Where `core_pattern` names a program, as on Ubuntu, that takes long and the engine's sockets stay open meanwhile. Linux only."""
import json, os, pathlib, signal, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request

if sys.platform != "linux": sys.exit("only for Linux")
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}))
SLOW = "select count(*) from range(300000) a, range(300000) b where (a.range * b.range) % 7 = 1"


def ask(url, q):
    try: return OPEN.open(f"{url}/v1/query", data=q.encode(), timeout=60).status, ""
    except urllib.error.HTTPError as e: return e.code, json.load(e)["error"]["message"]


def engines(server): return [int(p) for p in subprocess.run(["pgrep", "-P", str(server.pid)], capture_output=True, text=True).stdout.split()]


print("core_pattern:", pathlib.Path("/proc/sys/kernel/core_pattern").read_text().strip())
home = tempfile.mkdtemp()
# As much as may be: the engine has to set its own limit.
server = subprocess.Popen(["bash", "-c", 'ulimit -S -c hard; exec "$0" serve --listen 127.0.0.1:0', os.path.abspath(sys.argv[1])], cwd=home, stderr=subprocess.PIPE, text=True)
try:
    url = server.stderr.readline().split()[-1]
    threading.Thread(target=server.stderr.read, daemon=True).start()
    for _ in range(3):
        assert ask(url, "select 1") == (200, "")
        got = []
        t = threading.Thread(target=lambda: got.append((ask(url, SLOW), time.monotonic())))
        t.start()
        time.sleep(1)
        assert not got, got
        hit = time.monotonic()
        for p in engines(server): os.kill(p, signal.SIGSEGV)
        t.join()
        (status, said), at = got[0]
        print(f"answered {at - hit:.2f} s after the crash: {status} {said}")
        assert status == 500 and "crashed" in said and at - hit < 5
finally:
    server.terminate()
    server.wait(20)
left = [f.name for f in pathlib.Path(home).iterdir() if f.name.startswith("core")]
assert not left, left
print("ok")
