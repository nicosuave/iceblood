# measure_bound.py DATA [QUERIES] [PROCESSES]: a fixed number of candidates ranked exactly, against as many as RaBitQ's error bound asks for, for
# queries of the data's own kind and for ones unlike it (each plus a random direction of its length). Needs measure_probes.py first.
import sys, multiprocessing as mp
import numpy as np
from ivf import Ivf, estimate, best
DATA = sys.argv[1]; QUERIES = int(sys.argv[2]) if len(sys.argv) > 2 else 40; PROCESSES = int(sys.argv[3]) if len(sys.argv) > 3 else 3
PROBES, BATCH = 32, 20

def queries(v):
    q = v.q[:QUERIES]; g = np.random.default_rng(7).normal(size=q.shape).astype(np.float32); u = q + g / np.linalg.norm(g, axis=1, keepdims=True)
    return np.concatenate([q, u / np.linalg.norm(u, axis=1, keepdims=True)])

def scores(part):
    """The best ten of some rows for every query."""
    v = Ivf(DATA); q = queries(v); s = q @ v.unit(slice(*part)).T; top = np.argpartition(-s, 10, 1)[:, :10]
    return np.take_along_axis(s, top, 1), top + part[0]

def work(job):
    part, truth = job; v = Ivf(DATA); q = queries(v); out = {}
    for i in part:
        kind = 'like the data' if i < QUERIES else 'unlike it'; goal = set(truth[i])
        rows, x, entry, r, w = v.read(q[i], np.argsort(((q[i] - v.c) ** 2).sum(1))[:PROBES]); exact = 2 - 2 * (x @ q[i])
        def add(name, some): out.setdefault((kind, name), []).append((len(some), len(goal & set(rows[some[np.argsort(exact[some])[:10]]])) / 10))
        e = estimate(np.where(r > 0, 1, -1).astype(np.float32), r, w); near = np.argsort(best(e, entry, len(rows)))
        for m in (30, 50, 100, 300, 1000): add(f'fixed {m}', near[:m])
        n = (r ** 2).sum(1); cos = np.abs(r).sum(1) / np.sqrt(n * v.d)  # between a residual and its code
        error = 2 * np.sqrt(n * (w ** 2).sum(1)) * np.sqrt((1 - cos ** 2) / cos ** 2) / np.sqrt(v.d - 1)
        for eps in (1.5, 1.9, 3.):
            low = np.full(len(rows), -np.inf); np.maximum.at(low, entry, e - eps * error); o = np.argsort(low); m = BATCH
            while m < len(o) and low[o[m]] <= np.partition(exact[o[:m]], 9)[9]: m += BATCH
            add(f'bound, {eps} deviations', o[:m])
        # As iceblood does: one batch, the deviation from the stored factor alone, and both bounds of a row's two entries.
        times = 2 * n / np.abs(r).sum(1); short = np.sqrt(1 - 2 / np.pi) * times * np.sqrt((w ** 2).sum(1)); full = best(e, entry, len(rows)); o = np.argsort(full)[:300]
        for eps in (1., 1.5, 1.9):
            low = np.full(len(rows), -np.inf); np.maximum.at(low, entry, e - eps * short); high = best(e + eps * short, entry, len(rows))
            keep = low[o] <= np.partition(high, 9)[9]; keep[:30] = True; add(f'one batch, {eps} deviations', o[keep])
        add('every row of the lists', np.arange(len(rows)))
    return out

if __name__ == '__main__':
    n = len(np.load(DATA + '/x.npy', mmap_mode='r'))
    with mp.Pool(PROCESSES) as p:
        s, t = (np.concatenate(a, 1) for a in zip(*p.map(scores, [(k, min(n, k + 100_000)) for k in range(0, n, 100_000)], 1)))
        truth = np.take_along_axis(t, np.argsort(-s, 1)[:, :10], 1); parts = p.map(work, [(range(k, 2 * QUERIES, PROCESSES), truth) for k in range(PROCESSES)])
    for name in parts[0]:
        a = np.array([x for p in parts for x in p.get(name, [])]); m = a[:, 0]
        print(f'{name[0]}, {name[1]}: {m.mean():.0f} ranked exactly (median {np.median(m):.0f}, p95 {np.quantile(m, .95):.0f}), recall {a[:, 1].mean():.4f}')
