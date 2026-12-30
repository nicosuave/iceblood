#!/usr/bin/env python3
"""How many cores a warm query keeps busy, and what runs meanwhile: perf samples of `iceblood serve`, counted per quarter of a millisecond.

    cores_busy.py ICEBLOOD LAKE QUERIES.sql Q[,Q..] [--workers N] [--perf PATH] [--few N]

QUERIES has one query a line, Q counts from 0. Prints for each query the best and median time, how many milliseconds of a run had how many
cores busy, the symbols that ran while at most --few cores (default 1) were, and those that took the most time overall. Linux, needs
kernel.perf_event_paranoid=-1, and kernel.kptr_restrict=0 for the kernel's symbols.
"""
import argparse, collections, os, re, signal, statistics, subprocess, tempfile, time, urllib.request

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("iceblood"); p.add_argument("lake"); p.add_argument("queries"); p.add_argument("numbers")
p.add_argument("--workers", type=int, default=os.cpu_count())
p.add_argument("--perf", default="perf")
p.add_argument("--few", type=int, default=1)
p.add_argument("--port", type=int, default=8140)
a = p.parse_args()
SQL = [q for q in open(a.queries).read().splitlines() if q.strip()]
WINDOW = 0.00025
url = f"http://127.0.0.1:{a.port}/v1/query"
name = os.path.basename(a.iceblood)[:15]


def ask(q):
    t = time.time()
    urllib.request.urlopen(urllib.request.Request(url, data=q.encode()), timeout=300).read()
    return (time.time() - t) * 1000


server = subprocess.Popen([a.iceblood, "serve", "--no-init", "--folder", a.lake, "--allow-paths", "--listen", f"127.0.0.1:{a.port}", "--workers", str(a.workers)],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
try:
    for _ in range(200):
        try:
            ask("SELECT 1")
            break
        except OSError:
            time.sleep(0.05)
    for n in map(int, a.numbers.split(",")):
        for _ in range(5):
            last = ask(SQL[n])
        runs = max(3, min(40, int(2000 / last)))
        with tempfile.TemporaryDirectory() as d:
            perf = subprocess.Popen([a.perf, "record", "-q", "-a", "-e", "cpu-clock", "-F", "4000", "-o", f"{d}/data", "sleep", "120"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.7)
            times = [ask(SQL[n]) for _ in range(runs)]
            perf.send_signal(signal.SIGINT)
            perf.wait()
            text = subprocess.run([a.perf, "script", "-i", f"{d}/data", "-F", "comm,tid,cpu,time,ip,sym"], capture_output=True, text=True).stdout
        windows = collections.defaultdict(dict)
        for l in text.splitlines():
            m = re.match(r"\s*(.+?)\s+\d+\s+\[(\d+)\]\s+([\d.]+):\s+[0-9a-f]+\s+(.*)", l)
            if m and m[1] == name:
                windows[int(float(m[3]) / WINDOW)][m[2]] = re.sub(r"\$[0-9a-f]{32}$", "", m[4])[:110]
        ms = WINDOW * 1000 / runs
        steps = [1, 2, 4, 8, 16, 32, 64, 96, 128, 160, 1 << 30]
        busy, few, whole = collections.Counter(), collections.Counter(), collections.Counter()
        for w in windows.values():
            busy[next(s for s in steps if len(w) <= s)] += ms
            whole.update(w.values())
            if len(w) <= a.few:
                few.update(w.values())
        print(f"\n{name} Q{n}, {a.workers} workers: best {min(times):.1f} ms, median {statistics.median(times):.1f}, CPU {sum(whole.values()) * ms:.0f} ms")
        print("  ms with at most N cores busy:", " ".join(f"{s if s < 1 << 30 else 'more'}:{busy[s]:.1f}" for s in steps if busy[s]))
        print(f"  while at most {a.few}:", *(f"\n    {c * ms:8.2f} ms  {s}" for s, c in few.most_common(8)))
        print("  overall:", *(f"\n    {c * ms:8.2f} ms  {s}" for s, c in whole.most_common(12)), flush=True)
finally:
    os.killpg(server.pid, signal.SIGTERM)
    server.wait()
