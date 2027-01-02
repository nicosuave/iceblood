"""The benchmark gate for distributed execution: all 22 TPC-H queries.

Every configuration runs the same SQL through the planner. Two workers with two cores each are compared with
one node that has a single worker's cores (one2) and one that has the cores of both (one4). The coordinator shares the
first worker's two cores, so a query that it runs by itself is no faster than one2. A result that differs from one4 fails, and so
does one in another order than its ORDER BY asks for. Without --config there is one distributed configuration, `workers`.

Each distributed configuration has to run every query on its workers, as --stats tells, but for those of --one-node, which are
cheaper on one node with the tables this is made for, scale factor 10. Smaller tables leave more of them on one node.
--nodes 4 takes four workers with one core each instead, and one1 in place of one2.

A server with less than 16 GB for its queries leaves glibc's heaps small and maps them again for each query, which a command doesn't.
The workers stand for larger servers, so they get a command's settings here; --small-heaps leaves them their own.

  gate.py --binary B --data DIR --queries DIR --out FILE [--against FILE] [--q 1,6] [--config NAME=FLAGS ...]

DIR holds a folder per table with Iceberg metadata. Its files should be in key order, and --shuffled names a copy with
the rows in random order, made by shuffle.py, for which everything is measured again: a speedup that needs the order shows. --against names an earlier --out file: a query more than
5% and 5 ms slower than there is a regression.
"""
import argparse, json, os, re, shutil, signal, socket, subprocess, sys, tempfile, time

from same_rows import same_rows

TABLES = 'lineitem orders customer partsupp part supplier nation region'.split()
ap = argparse.ArgumentParser()
ap.add_argument('--binary', required=True); ap.add_argument('--data', required=True); ap.add_argument('--queries', required=True)
ap.add_argument('--out', required=True); ap.add_argument('--against'); ap.add_argument('--q', default=','.join(map(str, range(1, 23))))
ap.add_argument('--config', action='append', help='NAME=FLAGS, by default workers=--replicated-joins'); ap.add_argument('--one-node', default='11,16', help='queries that need not run on workers')
ap.add_argument('--repeat', default='5'); ap.add_argument('--memory', default='3000')
ap.add_argument('--single', default='', help="more flags for one2 and one4, such as '--without join-cache': repeats of a query otherwise find the join inputs that the first run built")
ap.add_argument('--memory4', help="one4's memory: what all workers have together unless given")
ap.add_argument('--s3sim', help='read DIR, a bucket made by tests/academic/s3_lake.py, through this s3sim program: one link for each node')
ap.add_argument('--node-mbps', type=int, default=300, help="megabytes a second of a 2-core node's link, twice that for the 4-core node"); ap.add_argument('--latency-us', default='20000')
ap.add_argument('--cold', type=int, default=0, help='the median of this many runs that each start new processes, so that nothing is cached')
ap.add_argument('--hop-us', type=int, help="put link.py between the coordinator and the workers: this delay each way, --node-mbps")
ap.add_argument('--shuffled', help='a copy of --data with the rows in random order, measured after it')
ap.add_argument('--nodes', type=int, default=2, choices=[2, 4]); ap.add_argument('--small-heaps', action='store_true')
a = ap.parse_args()
if a.nodes == 4 and (a.s3sim or a.hop_us is not None): ap.error('--nodes 4 has no links')
TOKEN = 'gate' * 8
ENV = {**os.environ, 'ICEBLOOD_WORKER_TOKEN': TOKEN, 'ICEBLOOD_TOKEN': TOKEN}
CORES = [{0, 1}, {2, 3}] if a.nodes == 2 else [{i} for i in range(4)]
EACH = 4 // a.nodes
SMALL = f'one{EACH}'
# WHOLE_HEAPS in apps/iceblood/pages.blood.
HEAPS = {} if a.small_heaps or 'GLIBC_TUNABLES' in os.environ else {'GLIBC_TUNABLES': 'glibc.malloc.hugetlb=1:glibc.malloc.top_pad=67108864:glibc.malloc.mmap_threshold=33554432'}


def metadata(table):
    if a.s3sim: return f"'s3://{os.path.basename(a.data.rstrip('/'))}/{table}/metadata/v1.metadata.json'"
    version = open(f'{a.data}/{table}/metadata/version-hint.text').read().strip()
    return f"'{a.data}/{table}/metadata/v{version}.metadata.json'"


def node(link):
    """The environment of a node that reaches the simulated store over `link`."""
    return {**ENV, 'AWS_ENDPOINT_URL': f'http://127.0.0.1:{9101 + link}', 'AWS_ACCESS_KEY_ID': 'x', 'AWS_SECRET_ACCESS_KEY': 'x', 'AWS_REGION': 'us-east-1'} if a.s3sim else ENV


def pinned(sql):
    after = r'(?=\s*(?:,|\)|$|\n|where|join|left|on|group|order|;|n1|n2|l1|l2|l3))(\s+(?:n1|n2|l1|l2|l3)\b)?'
    for t in TABLES:
        sql = re.sub(rf'(\b(?:from|join)\s+|,\s*){t}\b' + after, lambda m: m[1] + metadata(t) + (m[2] or f' {t}'), sql, flags=re.I)
    return ' ' + sql


def run(sql, workers, cpus, flags):
    memory = (a.memory4 or str(a.nodes * int(a.memory))) if workers == 4 else a.memory
    cmd = [a.binary, '--no-init', '--workers', str(workers), '--memory', memory, '--stats', '--repeat', '1' if a.cold else a.repeat, *flags, sql]
    r = subprocess.run(cmd, capture_output=True, text=True, env=node(2 if workers == 4 else 0), timeout=300, preexec_fn=lambda: os.sched_setaffinity(0, cpus))
    times = [int(x) for x in re.findall(r'time_us=(\d+)', r.stderr + r.stdout)]
    kinds = re.findall(r'distributed (?:exchange: \d+ producers.*?\((\w+)\)|(gather): \d+ tasks)|(fragments?: [^\n]*)', r.stderr)
    return r, (min(times) / 1000 if times else None), kinds


def on_workers(stats):
    """Whether any part of a query ran on workers, as --stats says. A plan that was only weighed has other lines."""
    return bool(re.search(r'fragments: \d+ workers\b|distributed exchange: \d+ producers|distributed gather: \d+ tasks', stats))


def start(port, cpus, root):
    flags = ['--listen', f'127.0.0.1:{port}', '--allow-paths', '--queries', '4', '--trials', '0', '--workers', str(EACH), '--memory', a.memory, '--exchange-root', root]
    p = subprocess.Popen([a.binary, 'serve', '--no-init', *flags], env={**node(port - 7501), **HEAPS}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         preexec_fn=lambda: (os.setpgrp(), os.sched_setaffinity(0, cpus)))
    for _ in range(200):
        try: socket.create_connection(('127.0.0.1', port), 1).close(); break
        except OSError: time.sleep(.05)
    return p


root = tempfile.mkdtemp(prefix='gate-', dir='/dev/shm'); os.chmod(root, 0o700)
stores = [subprocess.Popen([a.s3sim, '--port', str(9101 + i), '--latency-us', a.latency_us, '--jitter-us', '10000', '--total-mbps', str(a.node_mbps * (2 if i == 2 else 1)), os.path.dirname(os.path.abspath(a.data))],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for i in range(3 if a.s3sim else 0)]
servers = [start(7501 + i, c, root) for i, c in enumerate(CORES)]


def measure(sql, name, flags):
    """One configuration's result, its time and how it was split."""
    times = []
    for _ in range(a.cold or 1):
        if a.cold and flags:
            for p in servers: os.killpg(p.pid, signal.SIGKILL); p.wait()
            servers[:] = [start(7501 + i, c, root) for i, c in enumerate(CORES)]
        r, ms, kinds = run(sql, 4 if name == 'one4' else EACH, set(range(4)) if name == 'one4' else CORES[0], flags)
        if r.returncode: break
        times.append(ms)
    return r, sorted(times)[len(times) // 2] if times else None, kinds


if a.hop_us is not None:
    stores.append(subprocess.Popen([sys.executable, os.path.dirname(os.path.abspath(__file__)) + '/link.py', str(a.hop_us), str(a.node_mbps), '7601:7501', '7602:7502']))
    time.sleep(.5)
near = 75 if a.hop_us is None else 76
base = ['--distributed', ','.join(f'http://127.0.0.1:{near}0{i + 1}' for i in range(a.nodes)), '--exchange-dir', root, '--worker-writes', '--exchange-mb', '4096']
configs = {SMALL: a.single.split(), 'one4': a.single.split(), **{c.split('=', 1)[0]: base + c.split('=', 1)[1].split() for c in a.config or ['workers=--replicated-joins']}}
bad, runs = [], {}
try:
    for order, a.data in [('', a.data), *([('shuffled ', a.shuffled)] if a.shuffled else [])]:
        out = runs[order] = {}
        if order: print('shuffled:')
        for q in a.q.split(','):
            sql, want, row = pinned(open(f'{a.queries}/q{q}.sql').read()), None, {}
            for name in ['one4', SMALL, *[c for c in configs if c not in (SMALL, 'one4')]]:
                flags = configs[name] or []
                r, ms, kinds = measure(sql, name, flags)
                if r.returncode: row[name] = {'error': r.stderr.strip()[-200:]}; bad.append(f'{order}Q{q} {name}: failed: {r.stderr.strip()[-160:]}'); continue
                if want is None: want = r.stdout
                same = same_rows(sql, want, r.stdout)
                row[name] = {'ms': round(ms, 1), 'same': same, 'workers': on_workers(r.stderr), 'exchanged': sum(map(int, re.findall(r'exchange worker writes: \d+ attempts, (\d+) bytes', r.stderr))), 'kinds': sorted({next(x for x in k if x) for k in kinds})}
                if not same: bad.append(f'{order}Q{q} {name}: a different result or order')
                if name not in (SMALL, 'one4') and not row[name]['workers'] and q not in a.one_node.split(','): bad.append(f'{order}Q{q} {name}: ran on one node')
            out[q] = row
            print(f'Q{q:>2} ' + '  '.join(f"{n} {v.get('ms', 'ERR')}{'' if v.get('same', 1) else ' DIFF'}{' [' + ','.join(v['kinds']) + ']' if v.get('kinds') else ''}" for n, v in row.items()), flush=True)
finally:
    for p in servers: os.killpg(p.pid, signal.SIGKILL)
    for p in stores: p.kill()
    shutil.rmtree(root, ignore_errors=True)
for s in servers: s.wait()
json.dump(runs[''] | {'shuffled': runs['shuffled ']} if a.shuffled else runs[''], open(a.out, 'w'), indent=1)
for order, out in runs.items():
    for n in configs: print(f"{order}{n}: {sum(out[q][n].get('ms', 0) for q in out):.0f} ms, {sum(out[q][n].get('ms', 1e9) < out[q][SMALL]['ms'] for q in out)} of {len(out)} faster than {SMALL}")
if a.against:
    old = json.load(open(a.against))
    for order, out in runs.items():
        for q in out:
            for n in configs:
                x, y = out[q].get(n, {}).get('ms'), (old.get('shuffled', {}) if order else old).get(q, {}).get(n, {}).get('ms')
                if x and y and x > y * 1.05 and x > y + 5: bad.append(f'{order}Q{q} {n}: {y} to {x} ms')
print('\n'.join(bad) or 'gate passed'); sys.exit(bool(bad))
