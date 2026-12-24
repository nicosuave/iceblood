"""two_builds.py A B LAKE QUERIES NAME...: wall and CPU time of two iceblood builds, taking turns.

Runs QUERIES/NAME.sql three times REPEAT (5) with each. Prints the best and median time, and the least CPU a run
took, in milliseconds. CPU is the steadier of the two on a shared machine."""
import os
import re
import resource
import subprocess
import sys

a, b, lake, queries, *names = sys.argv[1:]
repeat = int(os.environ.get('REPEAT', 5))


def cpu():
    u = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (u.ru_utime + u.ru_stime) * 1000


for name in names:
    wall, spent = {a: [], b: []}, {a: [], b: []}
    for _ in range(3):
        for binary in (a, b):
            before = cpu()
            p = subprocess.run([binary, '--workers', '4', '--repeat', str(repeat), '--folder', lake, '--file', f'{queries}/{name}.sql'], capture_output=True, text=True)
            if p.returncode: sys.exit(f'{binary} {name}: {p.stderr[:300]}')
            wall[binary] += [int(x) / 1000 for x in re.findall(r'time_us=(\d+)', p.stderr)]
            spent[binary].append((cpu() - before) / repeat)
    middle = lambda v: sorted(v)[len(v) // 2]
    change = 100 * (min(spent[b]) / min(spent[a]) - 1)
    print(f'{name}: best {min(wall[a]):.0f} -> {min(wall[b]):.0f}  median {middle(wall[a]):.0f} -> {middle(wall[b]):.0f}  cpu {min(spent[a]):.0f} -> {min(spent[b]):.0f} ({change:+.1f}%)', flush=True)
