# measure_probes.py DATA [ROWS...]: how many lists a search has to read as a table grows, with lists = min(2 sqrt(rows), rows / 200)
# and a second copy placed by SOAR. Reads x.npy and q.npy, which prepare.py makes. Leaves ivf.npz in DATA for measure_layout.py and
# measure_bound.py when ROWS is 1000000. One size at a time, so that a million rows need about 6 GB.
import sys
import numpy as np, faiss
D = sys.argv[1] + '/'; SIZES = [int(a) for a in sys.argv[2:]] or [50_000, 200_000, 1_000_000]
K, NEAR, QUERIES, CHUNK = 10, 24, 300, 50_000
X = np.load(D + 'x.npy', mmap_mode='r'); Q = np.load(D + 'q.npy')[:QUERIES]; Q = Q / np.linalg.norm(Q, axis=1, keepdims=True)
rng = np.random.default_rng(1)

def unit(rows):
    x = np.array(X[rows]); return x / np.linalg.norm(x, axis=1, keepdims=True)

def soar(x, near, c):
    """The second list: least squared residual plus its squared share along the first residual."""
    first = x - c[near[:, 0]]; length = (first ** 2).sum(1); best = np.full(len(x), np.inf); second = near[:, 1].copy()
    for j in range(1, near.shape[1]):
        r = x - c[near[:, j]]; along = np.einsum('ij,ij->i', r, first)
        loss = np.einsum('ij,ij->i', r, r) + along ** 2 / np.maximum(length, 1e-12)
        better = loss < best; best[better] = loss[better]; second[better] = near[better, j]
    return second

for n in SIZES:
    rows = np.sort(rng.choice(len(X), n, replace=False)) if n < len(X) else np.arange(n)
    lists = min(2 * int(n ** .5), n // 200)
    km = faiss.Kmeans(X.shape[1], lists, niter=8, seed=1); km.train(unit(rows[np.sort(rng.choice(n, min(n, lists * 64), replace=False))]))
    c = km.centroids; index = faiss.IndexFlatL2(X.shape[1]); index.add(c)
    first, second = np.empty(n, np.int32), np.empty(n, np.int32)
    score, truth = np.full((len(Q), K), -9., np.float32), np.zeros((len(Q), K), np.int64)
    for at in range(0, n, CHUNK):
        x = unit(rows[at:at + CHUNK]); near = index.search(x, NEAR)[1]
        first[at:at + len(x)] = near[:, 0]; second[at:at + len(x)] = soar(x, near, c)
        s = Q @ x.T; top = np.argpartition(-s, K, 1)[:, :K]
        score = np.concatenate([score, np.take_along_axis(s, top, 1)], 1); truth = np.concatenate([truth, top + at], 1)
        o = np.argsort(-score, 1)[:, :K]; score = np.take_along_axis(score, o, 1); truth = np.take_along_axis(truth, o, 1)
    probes = index.search(Q, lists)[1]; rank = np.argsort(probes, 1)
    need = np.minimum(np.take_along_axis(rank, first[truth], 1), np.take_along_axis(rank, second[truth], 1))
    size = np.bincount(first, minlength=lists) + np.bincount(second, minlength=lists)
    enough = next(p for p in range(1, lists + 1) if (need < p).mean() >= .97)
    print(f'{n:,} rows, {lists:,} lists, largest {size.max():,}, median {int(np.median(size)):,}; .97 needs {enough} lists')
    for p in (8, 16, 32, 64, 128): print(f'  {p:3} lists: reached {(need < p).mean():.3f}, rows read {size[probes[:, :p]].sum(1).mean():,.0f}', flush=True)
    if n == len(X): np.savez(D + 'ivf.npz', c=c, first=first, second=second, truth=truth, probes=probes[:, :64])
