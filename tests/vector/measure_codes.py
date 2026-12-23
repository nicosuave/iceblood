# measure_codes.py DATA: recall by bits of a RaBitQ code and by how many candidates are ranked exactly.
import sys
import numpy as np, faiss, time
from concurrent.futures import ThreadPoolExecutor
T=time.time()
D=sys.argv[1]+'/'; X=np.load(D+'xn.npy',mmap_mode='r'); Q=np.load(D+'q.npy')[:200]; Q=Q/np.linalg.norm(Q,axis=1,keepdims=True)
G=np.load(D+'gt.npy')[:200,:10]; C=np.load(D+'C.npy'); a=np.load(D+'a.npy')[:,0]
rng=np.random.default_rng(0); R,_=np.linalg.qr(rng.standard_normal((768,768))); R=R.astype(np.float32)
order=np.argsort(a,kind='stable'); st=np.searchsorted(a[order],np.arange(2049))
ix=faiss.IndexFlatL2(768); ix.add(C); _,P=ix.search(Q,64); CR=C@R; QR=Q@R
B={1:0,3:2.051,5:2.916,8:3.922}; ks=(10,15,20,30,50,100,200,400)
need=np.unique(P)
def enc(l):
    rid=np.sort(order[st[l]:st[l+1]])
    if len(rid)==0: return l,None
    x=np.asarray(X[rid]); r=x@R-CR[l]; n=np.linalg.norm(r,axis=1)+1e-12; o=r/n[:,None]; out={}
    for b,c in B.items():
        if b==1: y=np.where(o>0,1,-1).astype(np.int8); f=1.
        else: m=2**(b-1); y=np.clip(np.floor(o*(m*768**.5/c)),-m,m-1).astype(np.int8); 
        z=y.astype(np.float32)+(0 if b==1 else .5); zn=np.linalg.norm(z,axis=1); oo=(z*o).sum(1)/zn
        out[b]=(y,1/(zn*oo),oo)
    return l,(rid,n,out,((x[:,None,:]*0).sum() if 0 else None))
with ThreadPoolExecutor(4) as p: L=dict(p.map(enc,need))
print('encoded',len(need),time.time()-T,flush=True)
def one(i):
    ids=[];E={b:[] for b in B};er=[]
    for l in P[i]:
        if L[l] is None: continue
        rid,n,out,_=L[l]; q=QR[i]-CR[l]; qn=q@q; ids.append(rid)
        for b in B:
            y,w,oo=out[b]; ip=y.astype(np.float32)@q+(0 if b==1 else .5*q.sum()); E[b].append(n*n+qn-2*n*ip*w)
            if b==1: er.append(2*n*np.sqrt(qn)*np.sqrt((1-oo**2)/oo**2)*1.9/np.sqrt(767))
    ids=np.concatenate(ids); h={}
    for b in B:
        o=ids[np.argsort(np.concatenate(E[b]))[:400]]
        for k in ks: h[b,k]=np.isin(G[i],o[:k]).sum()
    s=np.sort(ids); d=((np.asarray(X[s])-Q[i])**2).sum(1); kth=np.sort(d)[9]
    return np.isin(G[i],ids).sum(),h,((np.concatenate(E[1])-np.concatenate(er))<=kth).sum(),len(ids)
with ThreadPoolExecutor(4) as p: r=list(p.map(one,range(200)))
print('cap',sum(x[0] for x in r)/2000,'rows',np.mean([x[3] for x in r]))
for b in B: print(b,'bit',[(k,round(sum(x[1][b,k] for x in r)/2000,4)) for k in ks])
c=[x[2] for x in r]; print('bound 1.9: mean',np.mean(c),'median',np.median(c),'p95',np.percentile(c,95)); print(time.time()-T)
