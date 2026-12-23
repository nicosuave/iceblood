# unlike.py DATA: queries that are unlike the vectors of DATA, for recall.py, from DATA/q.npy which prepare.py makes: `noise.npy`,
# each a query plus a random direction of the same length, `pair.npy`, each two queries added, and `random.npy`, random directions.
import sys, numpy as np
D = sys.argv[1]; r = np.random.default_rng(5); q = np.load(D + '/q.npy')[:300]; q = q / np.linalg.norm(q, axis=1, keepdims=True)
g = r.normal(size=(100, q.shape[1])); g /= np.linalg.norm(g, axis=1, keepdims=True)
for name, x in [('noise', q[:100] + g), ('pair', q[100:200] + q[200:]), ('random', g)]: np.save(f'{D}/{name}.npy', x.astype(np.float32))
