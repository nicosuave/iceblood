# measure_reach.py TRAIN.parquet TEST.parquet cosine|l2 [ROWS]: a fixed number of lists against one that depends on how far the centroids
# are from the query, as vector.REACH does. The files have a column emb, as VectorDBBench's sets do. Lists = min(2 sqrt(rows), rows / 200),
# with a second copy placed by SOAR. For 400 test queries, 400 stored rows that training left out, and the test queries plus a random
# vector of their length: lists read, rows read, and how many of the 10 nearest are in those lists.
import sys
import numpy as np, faiss, pyarrow.parquet as pq
K, QUERIES, NEAR, CHUNK = 10, 400, 12, 20_000
rng = np.random.default_rng(1)

def load(path, rows=None):
    t = pq.read_table(path, columns=['emb'])['emb'].combine_chunks()
    x = t.values.to_numpy().astype(np.float32).reshape(len(t), -1)[:rows]
    return x / np.linalg.norm(x, axis=1, keepdims=True) if sys.argv[3] == 'cosine' else x

def soar(x, near, c):
    """The second list: least squared residual plus its squared share along the first residual."""
    first = x - c[near[:, 0]]; length = (first ** 2).sum(1); best = np.full(len(x), np.inf); second = near[:, 1].copy()
    for j in range(1, near.shape[1]):
        r = x - c[near[:, j]]; along = np.einsum('ij,ij->i', r, first)
        loss = np.einsum('ij,ij->i', r, r) + along ** 2 / np.maximum(length, 1e-12)
        better = loss < best; best[better] = loss[better]; second[better] = near[better, j]
    return second

x = load(sys.argv[1], int(sys.argv[4]) if len(sys.argv) > 4 else None); q = load(sys.argv[2], QUERIES); n, d = x.shape
lists = min(2 * int(n ** .5), n // 200); held = rng.choice(n, QUERIES, replace=False)
km = faiss.Kmeans(d, lists, niter=8, seed=1); km.train(x[np.setdiff1d(rng.choice(n, min(n, lists * 64), replace=False), held)])
c = km.centroids; index = faiss.IndexFlatL2(d); index.add(c); exact = faiss.IndexFlatL2(d); exact.add(x)
noise = rng.normal(size=q.shape).astype(np.float32); noise = q + noise * np.linalg.norm(q, axis=1, keepdims=True) / np.linalg.norm(noise, axis=1, keepdims=True)
if sys.argv[3] == 'cosine': noise /= np.linalg.norm(noise, axis=1, keepdims=True)
first, second = np.empty(n, np.int32), np.empty(n, np.int32)
for at in range(0, n, CHUNK):
    part = x[at:at + CHUNK]; near = index.search(part, NEAR)[1]
    first[at:at + len(part)] = near[:, 0]; second[at:at + len(part)] = soar(part, near, c)
size = np.bincount(first, minlength=lists) + np.bincount(second, minlength=lists)
print(f'{n:,} rows of {d}, {lists:,} lists')
for name, a in (('test queries', q), ('stored rows', x[held]), ('with noise', noise)):
    near = exact.search(a, K + 1)[1]
    truth = np.array([[r for r in row if name != 'stored rows' or r != held[i]][:K] for i, row in enumerate(near)])
    far, probes = index.search(a, lists); far = np.sqrt(np.maximum(far, 0)); rank = np.argsort(probes, 1)
    need = np.minimum(np.take_along_axis(rank, first[truth], 1), np.take_along_axis(rank, second[truth], 1))
    rules = [(f'fixed {p}', np.full(len(a), p)) for p in (16, 24, 32, 48, 64)]
    rules += [(f'{lo} to 64 within {e}', np.clip((far <= e * far[:, :1]).sum(1), lo, min(64, lists))) for lo in (16, 24) for e in (1.08, 1.1, 1.12, 1.15)]
    print(name)
    for rule, p in rules:
        rows = np.mean([size[probes[i, :p[i]]].sum() for i in range(len(a))])
        print(f'  {rule:18} {p.mean():5.1f} lists, {rows:8,.0f} rows, reached {(need < p[:, None]).mean():.3f}', flush=True)
