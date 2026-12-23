# measure_centroids.py DATA: recall with centroids of 32, 8 and 4 bits, a tree of them, and lists pruned by distance.
import sys
import numpy as np, faiss
D=sys.argv[1]+'/'; Q=np.load(D+'q.npy'); Q/=np.linalg.norm(Q,axis=1,keepdims=True); G=np.load(D+'gt.npy')[:,:10]; C=np.load(D+'C.npy'); a=np.load(D+'a.npy')[:,0]
sz=np.bincount(a,minlength=2048)
def cap(d2,name):
    P=np.argsort(d2,1); rk=np.argsort(P,1); r=np.take_along_axis(rk,a[G],1)
    print(name,[(n,round(float((r<n).mean()),4)) for n in (16,32,64,128)])
f=((Q[:,None]**2).sum(2)-2*Q@C.T+(C**2).sum(1)); cap(f,'f32 centroids')
lo=C.min(1,keepdims=True); st=(C.max(1,keepdims=True)-lo)/255; C8=np.round((C-lo)/st)*st+lo; cap((-2*Q@C8.T+(C8**2).sum(1)),'8-bit')
st=(C.max(1,keepdims=True)-lo)/15; C4=np.round((C-lo)/st)*st+lo; cap((-2*Q@C4.T+(C4**2).sum(1)),'4-bit')
km=faiss.Kmeans(768,45,niter=15,seed=1,max_points_per_centroid=10**6,min_points_per_centroid=1); km.train(C); T=km.centroids; m=km.index.search(C,1)[1][:,0]
dt=-2*Q@T.T+(T**2).sum(1); o=np.argsort(dt,1)
for beam in (4,8,12,16):
    ok=np.zeros((1000,45),bool); np.put_along_axis(ok,o[:,:beam],True,1); g=np.where(ok[:,m],f,1e9); cap(g,f'tree 45 roots beam {beam} ({ok[:,m].sum(1).mean():.0f} centroids read)')
# distance ratio pruning (SPANN eps2) adaptive probing at equal mean lists
P=np.argsort(f,1); s=np.sort(f,1); r=np.take_along_axis(np.argsort(P,1),a[G],1)
for e in (.1,.15,.2,.25,.3,.35):
    n=np.minimum((s<=s[:,:1]*(1+e)).sum(1),512); print('adaptive eps',e,'mean lists %.1f max %d'%(n.mean(),n.max()),'cap %.4f p5 %.2f'%((r<n[:,None]).mean(),np.percentile((r<n[:,None]).mean(1),5)))
for k in (45,60,90): print('fixed',k,'%.4f p5 %.2f'%((r<k).mean(),np.percentile((r<k).mean(1),5)))
