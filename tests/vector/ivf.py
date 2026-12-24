# The index that measure_probes.py leaves in DATA, for measure_layout.py and measure_bound.py: its lists, turned as RaBitQ turns vectors.
import numpy as np

class Ivf:
    def __init__(s, data):
        z = np.load(data + '/ivf.npz'); s.c, s.first, s.second, s.truth, s.probes = (z[k] for k in ('c', 'first', 'second', 'truth', 'probes'))
        s.x = np.load(data + '/x.npy', mmap_mode='r'); q = np.load(data + '/q.npy'); s.q = q / np.linalg.norm(q, axis=1, keepdims=True)
        s.n, s.d = s.x.shape; s.lists = len(s.c)
        s.turn = np.linalg.qr(np.random.default_rng(7).normal(size=(s.d, s.d)))[0].astype(np.float32); s.turned = s.c @ s.turn.T
        rows = np.concatenate([np.arange(s.n)] * 2); of = np.concatenate([s.first, s.second]); s.rows = rows[np.lexsort((rows, of))]
        s.count = np.bincount(of, minlength=s.lists); s.start = np.concatenate([[0], np.cumsum(s.count)])

    def unit(s, rows):
        x = np.array(s.x[rows]); return x / np.linalg.norm(x, axis=1, keepdims=True)

    def read(s, q, probes):
        """The distinct rows of the lists, their vectors, and for each entry of a list: which of those rows it is, the row's residual and the query's."""
        at = np.concatenate([np.arange(s.start[k], s.start[k + 1]) for k in probes]); of = np.repeat(probes, s.count[probes])
        rows, entry = np.unique(s.rows[at], return_inverse=True); x = s.unit(rows)
        return rows, x, entry, (x @ s.turn.T)[entry] - s.turned[of], (s.turn @ q)[None] - s.turned[of]

def estimate(code, r, q):
    """RaBitQ's estimate of the squared distance, for codes of any width."""
    n = np.einsum('ij,ij->i', r, r); return n + np.einsum('ij,ij->i', q, q) - 2 * np.einsum('ij,ij->i', code, q) * n / np.maximum(np.einsum('ij,ij->i', code, r), 1e-12)

def best(estimates, entry, rows):
    """Each row's better estimate, as a row counts once."""
    e = np.full(rows, np.inf); np.minimum.at(e, entry, estimates); return e
