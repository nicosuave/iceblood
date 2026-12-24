# measure_layout.py DATA [QUERIES] [PROCESSES]: requests and bytes of a top 10 by how lists and raw vectors are ordered in the file, and recall by
# the width of codes. Needs measure_probes.py first. 40 queries in 3 processes take about a minute and 5 GB.
import sys, multiprocessing as mp
import numpy as np
from ivf import Ivf, estimate, best
DATA = sys.argv[1]; QUERIES = int(sys.argv[2]) if len(sys.argv) > 2 else 40; PROCESSES = int(sys.argv[3]) if len(sys.argv) > 3 else 3
PROBES, FACTORS, MOST = 32, 12, 8 << 20  # bytes of a code's factors and row address; the longest request

def path(c):
    """The centroids, each followed by the nearest one that isn't placed yet."""
    left = np.ones(len(c), bool); at = 0; out = []
    while True:
        out.append(at); left[at] = False
        if not left.any(): return np.array(out)
        d = ((c - c[at]) ** 2).sum(1); d[~left] = np.inf; at = int(d.argmin())

def requests(start, length, gap):
    """How many requests and bytes the ranges take if gaps of up to `gap` bytes are read too."""
    o = np.argsort(start); a, b = start[o], (start + length)[o]; n, total, s, e = 1, 0, a[0], b[0]
    for x, y in zip(a[1:], b[1:]):
        if x <= e + gap and y - s <= MOST: e = max(e, y)
        else: total += e - s; n += 1; s, e = x, y
    return n, (total + e - s) / 1e6

def wide(r, bits):
    """A code of `bits` a dimension, with the best of four steps for each vector."""
    peak = np.abs(r).max(1, keepdims=True); score = None
    for f in (1., .8, .6, .45):
        step = 2 * peak * f / 2 ** bits; y = (np.clip(np.floor(r / step), -2 ** (bits - 1), 2 ** (bits - 1) - 1) + .5) * step
        s = (y * r).sum(1) / np.linalg.norm(y, axis=1)
        if score is None: score, code = s, y
        else: m = s > score; score[m] = s[m]; code[m] = y[m]
    return code

def work(part):
    v = Ivf(DATA); out = {}; add = lambda name, x: out.setdefault(name, []).append(x)
    by_path = np.argsort(path(v.c)); orders = {'cluster id': np.arange(v.lists), 'path': by_path}; raw = {'row': np.arange(v.n)}
    for name, place in orders.items(): at = np.empty(v.n, np.int64); at[np.lexsort((np.arange(v.n), place[v.first]))] = np.arange(v.n); raw['list, by ' + name] = at
    for i in part:
        probes = v.probes[i, :PROBES]; rows, x, entry, r, q = v.read(v.q[i], probes); truth = set(v.truth[i]); exact = -(x @ v.q[i])
        found = lambda some: len(truth & set(rows[some])) / 10
        ranked = lambda some: found(some[np.argsort(exact[some])[:10]])
        o = np.argsort(best(estimate(np.where(r > 0, 1, -1).astype(np.float32), r, q), entry, len(rows)))
        add('recall: every row of the lists', found(np.arange(len(rows)))); add('recall: 1 bit alone', found(o[:10]))
        for m in (30, 100): add(f'recall: 1 bit, {m} ranked exactly', ranked(o[:m]))
        for bits in (4, 6, 8):
            w = np.argsort(best(estimate(wide(r, bits), r, q), entry, len(rows)))
            add(f'recall: {bits} bits alone', found(w[:10])); add(f'recall: {bits} bits, 20 ranked exactly', ranked(w[:20]))
        for gap in (65_536, 524_288):
            for name, place in orders.items():
                order = np.argsort(place); start = np.empty(v.lists, np.int64); start[order] = np.concatenate([[0], np.cumsum(v.count[order])[:-1]])
                for bits in (1, 9):
                    size = v.d * bits // 8 + FACTORS; add(f'lists of {bits} bits by {name}, gaps to {gap >> 10} KB', requests(start[probes] * size, v.count[probes] * size, gap))
            size = 4 * v.d + 4
            for name, at in raw.items(): add(f'100 raw vectors by {name}, gaps to {gap >> 10} KB', requests(at[rows[o[:100]]] * size, np.full(100, size), gap))
    return out

if __name__ == '__main__':
    with mp.Pool(PROCESSES) as p: parts = p.map(work, [range(k, QUERIES, PROCESSES) for k in range(PROCESSES)])
    for name in parts[0]:
        m = np.mean([x for p in parts for x in p[name]], 0)
        print(f'{name}: {m:.4f}' if np.ndim(m) == 0 else f'{name}: {m[0]:.1f} requests, {m[1]:.2f} MB')
