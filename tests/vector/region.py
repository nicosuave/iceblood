# region.py LAKE TABLE N [ROW]: a filter that keeps the N rows (id, emb) most like one row, for recall.py's WHERE. Most queries are
# about something else, so the rows that pass are in clusters far from them.
import sys, glob, numpy as np, pyarrow.parquet as pq
L, T, N = sys.argv[1], sys.argv[2], int(sys.argv[3]); ROW = int(sys.argv[4]) if len(sys.argv) > 4 else 12345
like, ids, r = [], [], None
for f in sorted(glob.glob(f'{L}/{T}/data/*.parquet')):
    if 'id' not in pq.read_schema(f).names: continue  # a delete file
    t = pq.ParquetFile(f).read(columns=['id', 'emb'])
    x = t.column('emb').combine_chunks().flatten().to_numpy(zero_copy_only=False).reshape(len(t), -1).astype(np.float32)
    if r is None: r = x[ROW] / np.linalg.norm(x[ROW])
    like.append(x @ r / np.linalg.norm(x, axis=1)); ids.append(t.column('id').to_numpy())
s = np.concatenate(like); print('id in (' + ','.join(map(str, np.concatenate(ids)[np.argpartition(-s, N)[:N]])) + ')')
