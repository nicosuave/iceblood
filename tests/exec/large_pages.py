"""large_pages.py BIN LAKE QUERIES: what large memory pages save on Linux, over all of QUERIES/*.sql.

Runs each query twice with them and twice without, and adds up the least wall and CPU time of each."""
import glob
import os
import subprocess
import sys
import time

binary, lake, queries = sys.argv[1:]
total = {0: [0.0, 0.0], 1: [0.0, 0.0]}
for f in sorted(glob.glob(f'{queries}/*.sql')):
    best = {}
    for large in (0, 1, 1, 0):
        env = dict(os.environ, GLIBC_TUNABLES=f'glibc.malloc.hugetlb={large}')
        start = time.time()
        p = subprocess.Popen([binary, '--folder', lake, '--file', f], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        _, status, used = os.wait4(p.pid, 0)
        if status:
            sys.exit(f'{f} failed')
        now = (time.time() - start, used.ru_utime + used.ru_stime)
        best[large] = [min(a, b) for a, b in zip(best.get(large, now), now)]
    for large, times in best.items():
        total[large] = [a + b for a, b in zip(total[large], times)]
for large, (wall, cpu) in total.items():
    print(f"{'large' if large else 'small'} pages: {wall:.2f} s, CPU {cpu:.2f} s")
