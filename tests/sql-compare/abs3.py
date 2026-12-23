# abs3.py QDIR LAKE A B [N] [queries]: two iceblood builds over simulated S3, cold, best of N.
import sys,os,glob,json,time,subprocess,urllib.request
qd,lake,A,B=sys.argv[1:5]; N=int(sys.argv[5]) if len(sys.argv)>5 else 2; only=sys.argv[6].split(',') if len(sys.argv)>6 else None
op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def sim(p,d=None): return op.open(urllib.request.Request('http://127.0.0.1:9100/_sim/'+p,data=d,method='POST' if d is not None else 'GET')).read()
sim('set?latency-us=30000&jitter-us=10000&conn-mbps=90&total-mbps=600',b'')
k=lambda s,*n: next((s[x] for x in n if x in s),0)
def run(b,f):
    sim('reset',b''); t=time.time(); r=subprocess.run([b,'--warehouse','s3://'+lake,'--file',f],capture_output=True); assert r.returncode==0,r.stderr[-300:]
    t=time.time()-t; s=json.loads(sim('stats')); return t*1e3,k(s,'reads','gets','requests'),k(s,'read_bytes','bytes','bytes_sent')/1e6,r.stdout
rows=[]
for f in sorted(glob.glob(qd+'/*.sql')):
    n=os.path.basename(f)[:-4]
    if only and n not in only: continue
    a=[];b=[]
    for i in range(N): a.append(run(A,f)); b.append(run(B,f))
    if a[0][3]!=b[0][3]: print('DIFFERS',n)
    rows.append((n,min(x[0] for x in a),min(x[0] for x in b),a[0][1],b[0][1],a[0][2],b[0][2]))
print('total',*[round(sum(r[i] for r in rows)) for i in range(1,7)])
for r in sorted(rows,key=lambda r:r[2]/r[1]): print(f'{r[0]} {r[1]:.0f}->{r[2]:.0f} ms req {r[3]}->{r[4]} MB {r[5]:.1f}->{r[6]:.1f}')
