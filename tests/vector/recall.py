# recall.py BIN LAKE TABLE Q.npy [N] [K] [LISTS...]: how many of the true K nearest rows (id, emb; cosine) an index finds for the
# first N queries, for each number of lists looked at. The truth is computed here with numpy, from the table's Parquet files.
# Prints recall, rows ranked, and the median and 95th percentile of the time that the engine reports, one query to a process.
# With the environment variable WHERE only the rows that pass it count, and the truth is what the exact search of the engine finds.
import os, sys, subprocess, glob, re, numpy as np, pyarrow.parquet as pq
B, L, T, Q = sys.argv[1:5]; N = int((sys.argv + ['100'])[5] if len(sys.argv) > 5 else 100); K = int(sys.argv[6]) if len(sys.argv) > 6 else 10
LISTS = [int(x) for x in sys.argv[7:]] or [8, 16, 32, 64]
q = np.load(Q)[:N].astype(np.float32); qn = q / np.linalg.norm(q, axis=1, keepdims=True)
best = np.full((N, K), -np.inf, np.float32); ids = np.zeros((N, K), np.int64)
kept = f'{L}/{T}-nearest-{N}-{K}.npy'  # the truth takes long to compute over a large table
W = os.environ.get('WHERE', ''); only = f' where {W}' if W else ''
if W: pass
elif os.path.exists(kept): ids = np.load(kept)
else:
    for f in glob.glob(f'{L}/{T}/data/*.parquet'):
        for b in pq.ParquetFile(f).iter_batches(50000, columns=['id', 'emb']):
            x = b.column('emb').flatten().to_numpy(zero_copy_only=False).reshape(len(b), -1).astype(np.float32)
            s = qn @ (x / np.linalg.norm(x, axis=1, keepdims=True)).T
            at = np.argpartition(-s, K, axis=1)[:, :K]
            s = np.concatenate([best, np.take_along_axis(s, at, 1)], 1); i = np.concatenate([ids, b.column('id').to_numpy()[at]], 1)
            o = np.argsort(-s, axis=1)[:, :K]; best = np.take_along_axis(s, o, 1); ids = np.take_along_axis(i, o, 1)
    np.save(kept, ids)
def ask(i, n):
    v = '[' + ','.join(repr(float(x)) for x in q[i]) + ']'
    how = f'list_cosine_distance(emb, {v})' if n == 0 else f'approx_list_cosine_distance(emb, {v}, {n})'
    p = subprocess.run([B, '--warehouse', L, '--stats', f'select id from {T}{only} order by {how} limit {K}'], capture_output=True, text=True)
    if p.returncode: sys.exit(p.stderr)
    o = p.stdout + p.stderr
    got = [int(x) for x in p.stdout.split('\n')[1:] if re.fullmatch(r'-?\d+', x)]
    if W and n == 0: ids[i] = got
    return len(set(got) & set(ids[i].tolist())) / K, int(re.findall(r': (\d+) rows read', o)[-1]), int(re.search(r'time_us=(\d+)', o)[1]) / 1000
for n in ([0] if W else []) + [x for x in LISTS if x or not W]:
    r = np.array([ask(i, n) for i in range(N)])
    print(f'{n or "all rows, exact"} lists: recall {r[:, 0].mean():.4f}, worst {r[:, 0].min():.1f}, {r[:, 1].mean():.0f} rows ranked, {np.median(r[:, 2]):.1f} ms, p95 {np.percentile(r[:, 2], 95):.1f} ms', flush=True)
