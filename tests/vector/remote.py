# remote.py S3SIM DATA/q.npy N K LISTS BIN@ROOT...: recall, requests, bytes and latency of the top K of N queries over the table
# s3://lake/emb of mk_s3.py below ROOT, which has an ivf index for cosine, or for L2 with METRIC=l2. Starts an s3sim for each, with 30 ms to the first byte and
# 90 MB/s a connection unless LATENCY_US and CONN_MBPS say otherwise. Every query is a process of its own, so nothing is cached.
# The BIN@ROOT take turns query by query. The truth is computed with numpy once and kept beside Q. The tables must have the same rows.
# LISTS 0 leaves the number of lists to the engine. With a filter in the environment variable WHERE, the truth is what the first BIN finds exactly.
import os, sys, re, glob, json, subprocess, time, socket, urllib.request, numpy as np, pyarrow.parquet as pq
SIM, Q, N, K, LISTS = *sys.argv[1:3], *map(int, sys.argv[3:6])
runs = [b.split('@') for b in sys.argv[6:]]
L2 = os.environ.get('METRIC', 'cosine') == 'l2'; name = 'list_distance' if L2 else 'list_cosine_distance'
q = np.load(Q)[:N].astype(np.float32)
def truth(root):
    kept = f'{Q[:-4]}-nearest-{N}-{K}.npy'
    if os.path.exists(kept): return np.load(kept)
    qn = q if L2 else q / np.linalg.norm(q, axis=1, keepdims=True); best = np.full((N, K), -np.inf, np.float32); ids = np.zeros((N, K), np.int64)
    for f in glob.glob(f'{root}/lake/emb/data/*.parquet'):
        for b in pq.ParquetFile(f).iter_batches(50000, columns=['id', 'emb']):
            x = b.column('emb').flatten().to_numpy(zero_copy_only=False).reshape(len(b), -1).astype(np.float32)
            s = 2 * qn @ x.T - (x ** 2).sum(1) if L2 else qn @ (x / np.linalg.norm(x, axis=1, keepdims=True)).T
            at = np.argpartition(-s, K, axis=1)[:, :K]
            s = np.concatenate([best, np.take_along_axis(s, at, 1)], 1); i = np.concatenate([ids, b.column('id').to_numpy()[at]], 1)
            o = np.argsort(-s, axis=1)[:, :K]; best = np.take_along_axis(s, o, 1); ids = np.take_along_axis(i, o, 1)
    np.save(kept, ids); return ids
def serve(root):
    with socket.socket() as x: x.bind(('127.0.0.1', 0)); port = x.getsockname()[1]
    return port, subprocess.Popen([SIM, '--port', str(port), '--latency-us', os.environ.get('LATENCY_US', '30000'), '--conn-mbps', os.environ.get('CONN_MBPS', '90'), root], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
sims = {root: serve(root) for root in {r for _, r in runs}}
web = urllib.request.build_opener(urllib.request.ProxyHandler({}))
def sim_get(port, p, post=False): return web.open(urllib.request.Request(f'http://127.0.0.1:{port}/_sim/{p}', method='POST' if post else 'GET', data=b'' if post else None)).read()
W = os.environ.get('WHERE', ''); only = f' where {W}' if W else ''
def ask(b, root, i, exact=False):
    port = sims[root][0]
    env = {**os.environ, 'NO_PROXY': '127.0.0.1', 'no_proxy': '127.0.0.1', 'AWS_ENDPOINT_URL': f'http://127.0.0.1:{port}', 'AWS_ACCESS_KEY_ID': 'x', 'AWS_SECRET_ACCESS_KEY': 'y', 'AWS_REGION': 'us-east-1'}
    v = '[' + ','.join(repr(float(x)) for x in q[i]) + ']'
    sim_get(port, 'reset', True)
    how = f'{name}(emb, {v})' if exact else f'approx_{name}(emb, {v}{f", {LISTS}" if LISTS else ""})'
    p = subprocess.run([b, '--folder', 's3://lake', '--stats', f'select id from emb{only} order by {how} limit {K}'], capture_output=True, text=True, env=env)
    if p.returncode: sys.exit(p.stderr)
    st = json.loads(sim_get(port, 'stats')); got = {int(x) for x in p.stdout.split('\n')[1:] if re.fullmatch(r'-?\d+', x)}
    if exact: return np.array(sorted(got))
    return len(got & set(true[i].tolist())) / K, st['gets'] + st['heads'] + st['lists'], st['bytes'] / 1e6, int(re.search(r'time_us=(\d+)', p.stdout + p.stderr)[1]) / 1000
try:
    for port, _ in sims.values():
        for _ in range(100):
            try: sim_get(port, 'stats'); break
            except OSError: time.sleep(0.05)
    true = [ask(*runs[0], i, True) for i in range(N)] if W else truth(runs[0][1])
    r = np.array([[ask(b, root, i) for b, root in runs] for i in range(N)])
    for j, (b, root) in enumerate(runs):
        x = r[:, j]; print(f'{os.path.basename(b)}@{os.path.basename(root)}: recall {x[:, 0].mean():.4f}, worst {x[:, 0].min():.1f}, {x[:, 1].mean():.1f} requests, {x[:, 2].mean():.2f} MB, p50 {np.median(x[:, 3]):.0f} ms, p95 {np.percentile(x[:, 3], 95):.0f} ms', flush=True)
finally:
    for _, p in sims.values(): p.kill()
