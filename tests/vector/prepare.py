# prepare.py DATA: turns the downloaded Parquet files in DATA into x.npy, q.npy and gt.npy for the other scripts.
import sys
D=sys.argv[1]
import numpy as np, pyarrow.parquet as pq
p=pq.ParquetFile(D+'/train.parquet')
X=np.lib.format.open_memmap(D+'/x.npy','w+',np.float32,(1000000,768)); ids=np.empty(1000000,np.int64)
at=0
for b in p.iter_batches(50000):
    n=len(b); X[at:at+n]=b.column(1).flatten().to_numpy().reshape(n,768); ids[at:at+n]=b.column(0).to_numpy(); at+=n
np.save(D+'/ids.npy',ids)
t=pq.read_table(D+'/test.parquet'); np.save(D+'/q.npy',t['emb'].combine_chunks().flatten().to_numpy().reshape(-1,768))
g=pq.read_table(D+'/neighbors.parquet'); G=g['neighbors_id'].combine_chunks().flatten().to_numpy().reshape(-1,1000)
inv=np.empty(1000000,np.int64); inv[ids]=np.arange(1000000); np.save(D+'/gt.npy',inv[G[:,:100]])
print(np.linalg.norm(X[:5],axis=1), t['id'][:3], g['id'][:3])
