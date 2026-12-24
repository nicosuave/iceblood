"""share.py BIN [ROWS]: what a fixed share of the memory costs a query that runs alone, and what two gain from it.

A server that gives each of N queries 1/N of its memory makes one that runs alone write to disk although the rest is
free. Runs a grouping and a join at all of the memory (MEMORY, 3200 MB), and at a half, a quarter and an eighth of it.
Then runs the grouping twice at once, with half each, and one after the other with all of it. Prints wall time and
peak RSS. Makes its Parquet files in a temporary directory."""
import os
import subprocess
import sys
import tempfile
import time

binary, rows = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 30_000_000
memory = int(os.environ.get('MEMORY', 3200))
folder = tempfile.mkdtemp()
MAKE = f"""
    set enable_progress_bar=false;
    copy (select (hash(i) % {rows})::bigint as k, 'name-' || hash(i, 1) % {rows // 2} as name, i as v from range({rows}) t(i))
    to '{folder}/big.parquet' (format parquet);
    copy (select i::bigint as k, 'label-' || i as label from range({rows // 2}) t(i)) to '{folder}/build.parquet' (format parquet)"""
subprocess.run([sys.executable, '-c', 'import duckdb, sys; duckdb.execute(sys.argv[1])', MAKE], check=True)
QUERIES = {
    'group': f"select count(*), max(n), sum(s) from (select k, name, count(*) as n, sum(v) as s from '{folder}/big.parquet' group by k, name)",
    'join': f"select count(*), max(b.label), max(a.name) from '{folder}/big.parquet' a join '{folder}/build.parquet' b on a.k = b.k where a.v % 2 + b.k >= 0",
}


def start(query, limit, workers):
    return subprocess.Popen([binary, '--no-init', '--workers', str(workers), '--cache-memory', '100', '--memory', str(limit), query],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)


def finish(p):
    out = p.stdout.read()
    _, status, used = os.wait4(p.pid, 0)
    if status: sys.exit(f'failed: {status}')
    return out, used.ru_maxrss / 1024


for name, query in QUERIES.items():
    answers = set()
    for part in (1, 2, 4, 8):
        best = None
        for _ in range(2):
            began = time.time()
            out, peak = finish(start(query, memory // part, 4))
            answers.add(out)
            best = min(best or (1e9, 0), (time.time() - began, peak))
        print(f'{name} alone, 1/{part} of {memory} MB: {best[0]:.2f} s, {best[1]:.0f} MB', flush=True)
    if len(answers) != 1: sys.exit(f'the answers differ: {answers}')
began = time.time()
both = [start(QUERIES['group'], memory // 2, 4) for _ in range(2)]
peaks = [finish(p)[1] for p in both]
print(f'two groups at once, half each: {time.time() - began:.2f} s, {sum(peaks):.0f} MB')
began = time.time()
peaks = [finish(start(QUERIES['group'], memory, 4))[1] for _ in range(2)]
print(f'two groups in turn, all of it: {time.time() - began:.2f} s, {max(peaks):.0f} MB')
subprocess.run(['rm', '-r', folder])
