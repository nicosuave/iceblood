#!/usr/bin/env python3
"""ClickBench's queries on a running `iceblood serve`: best of five warm runs of each, then queries a second with many clients.

    clickbench_clients.py URL QUERIES.sql NAME [CLIENTS [SECONDS]]

Each client (default 10) runs all queries again and again, each time in another order, for SECONDS (default 60).
"""
import random, sys, threading, time, urllib.request

url, name = sys.argv[1], sys.argv[3]
clients, seconds = int(sys.argv[4]) if len(sys.argv) > 4 else 10, float(sys.argv[5]) if len(sys.argv) > 5 else 60
SQL = [q for q in open(sys.argv[2]).read().splitlines() if q.strip()]


def ask(q):
    t = time.time()
    urllib.request.urlopen(urllib.request.Request(url, data=q.encode()), timeout=600).read()
    return time.time() - t


best = [min([ask(q) for _ in range(6)][1:]) for q in SQL]
print(name, "hot ms:", " ".join(f"Q{i}:{s * 1000:.1f}" for i, s in enumerate(best)))
print(f"{name} hot total {sum(best):.3f} s", flush=True)
end, done, failed = time.time() + seconds, [0] * clients, [0] * clients


def client(i):
    order = random.Random(i)
    while True:
        for q in order.sample(SQL, len(SQL)):
            if time.time() >= end:
                return
            try:
                ask(q)
                done[i] += 1
            except OSError:
                failed[i] += 1


threads = [threading.Thread(target=client, args=(i,)) for i in range(clients)]
start = time.time()
for t in threads:
    t.start()
for t in threads:
    t.join()
print(f"{name} {clients} clients: {sum(done) / (time.time() - start):.2f} queries a second, {sum(failed)} failed")
