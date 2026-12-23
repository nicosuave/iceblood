# measure_lists.py DATA: recall against rows read for one index, second copies (nearest list, SOAR) and an index a file.
# Leaves C.npy (centroids) and a.npy (nearest lists) in DATA for the next two.
import sys
import numpy as np, faiss, time
faiss.omp_set_num_threads(4)
D=sys.argv[1]+'/'
X=np.load(D+'x.npy'); 
for i in range(0,len(X),100000): X[i:i+100000]/=np.linalg.norm(X[i:i+100000],axis=1,keepdims=True)
Q=np.load(D+'q.npy'); Q/=np.linalg.norm(Q,axis=1,keepdims=True); G=np.load(D+'gt.npy')
np.save(D+'xn.npy',X)
rng=np.random.default_rng(1)
def train(rows,K,it=8,per=64):
    s=X[rng.choice(rows,min(len(rows),K*per),replace=False)] 
    km=faiss.Kmeans(768,K,niter=it,seed=1,max_points_per_centroid=per,min_points_per_centroid=1); km.train(s); return km.centroids.copy()
def near(C,V,k): 
    ix=faiss.IndexFlatL2(768); ix.add(C); return ix.search(V,k)
t=time.time(); C=train(np.arange(len(X)),2048); print('train',time.time()-t)
t=time.time(); d,a=near(C,X,24); print('assign',time.time()-t)
np.save(D+'C.npy',C); np.save(D+'a.npy',a)
# spill: SOAR lambda=1, candidates 24 nearest
sp=np.empty(len(X),np.int64); cl2=a[:,1]
for i in range(0,len(X),20000):
    x=X[i:i+20000]; r=x-C[a[i:i+20000,0]]; rn=r/np.linalg.norm(r,axis=1,keepdims=True)
    r2=x[:,None]-C[a[i:i+20000,1:]]; L=(r2**2).sum(2)+1.0*np.einsum('nkd,nd->nk',r2,rn)**2
    sp[i:i+20000]=a[np.arange(i,i+len(x)),1+L.argmin(1)]
np.save(D+'soar.npy',sp)
sz=np.bincount(a[:,0],minlength=2048); print('list sizes pct',np.percentile(sz,[0,5,50,95,100]))
_,P=near(C,Q,512); rank=np.full((len(Q),2048),9999); np.put_along_axis(rank,P,np.arange(512)[None],1)
def rep(name,assigns,szs):
    r=np.min([np.take_along_axis(rank,A[G[:,:10]],1) for A in assigns],0)
    for n in (4,8,16,32,64,128,256):
        print(name,n,'recall@10 cap %.4f'%(r<n).mean(),'p5 %.2f'%np.percentile((r<n).mean(1),5),'rows',int(szs[P[:,:n]].sum(1).mean()))
rep('single',[a[:,0]],sz)
rep('naive2',[a[:,0],cl2],sz+np.bincount(cl2,minlength=2048))
rep('soar',[a[:,0],sp],sz+np.bincount(sp,minlength=2048))
# per-file: 10 files of 100k, 205 lists each
hit={n:0 for n in (1,2,4,8,16,32)}; rows=dict(hit)
for f in range(10):
    R=np.arange(f*100000,(f+1)*100000); Cf=train(R,205); _,af=near(Cf,X[R],1); af=af[:,0]; _,Pf=near(Cf,Q,32); s=np.bincount(af,minlength=205)
    rk=np.full((len(Q),205),999); np.put_along_axis(rk,Pf,np.arange(32)[None],1)
    g=G[:,:10]; m=g//100000==f; rr=np.take_along_axis(rk,af[np.where(m,g-f*100000,0)],1)
    for n in hit: hit[n]+=((rr<n)&m).sum(); rows[n]+=s[Pf[:,:n]].sum(1).mean()
for n in hit: print('perfile',n,'x10 lists','recall cap %.4f'%(hit[n]/10000),'rows',int(rows[n]))
