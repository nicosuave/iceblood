# vs3.py QDIR LAKE BIN [QUERIES]: iceblood against DuckDB over simulated S3, both cold: time, requests, bytes. With PLAIN=1
# iceblood gets the tables as lists of files in a WITH, as DuckDB does in views.
from place import extensions
import sys,os,re,glob,json,tempfile,time,subprocess,urllib.request,duckdb
qd,lake,B=sys.argv[1:4]; U='http://127.0.0.1:9100/_sim/'
def sim(p,d=None): return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(U+p,data=d,method='POST' if d is not None else 'GET')).read()
sim('set?latency-us=30000&jitter-us=10000&conn-mbps=90&total-mbps=600',b'')
root=os.path.abspath(os.environ.get('S3_DIR','s3'))+'/'
views=[(t,['s3://'+f[len(root):] for f in glob.glob(f'{root}{lake}/{t}/data/**/*.parquet',recursive=True)]) for t in os.listdir(root+lake) if os.path.isdir(f'{root}{lake}/{t}/data')]
def stats():
    j=json.loads(sim('stats')); return j
def duck(q):
    c=duckdb.connect(); extensions(c,'httpfs'); c.execute("set threads=16; set s3_endpoint='127.0.0.1:9100'; set s3_use_ssl=false; set s3_url_style='path'; set s3_access_key_id='x'; set s3_secret_access_key='y'; set s3_region='us-east-1'")
    used=[v for v in views if re.search(r'\b'+v[0]+r'\b',q)]
    sim('reset',b''); t=time.time()
    for n,f in used: c.execute(f"create view {n} as from read_parquet({f!r})")
    c.execute(q).fetchall(); return time.time()-t
def plain(f):
    q=open(f).read().strip(); w=', '.join(f'{n} as (select * from read_parquet({u!r}))' for n,u in views if re.search(rf'\b{n}\b',q,re.I)); m=re.match(r'with\s+(recursive\s+)?',q,re.I)
    out=os.path.join(tempfile.gettempdir(),'plain-'+os.path.basename(f)); open(out,'w').write(f"with {m[1] or ''}{w}, {q[m.end():]}" if m else f'with {w} {q}'); return out
def ours(f):
    if os.environ.get('PLAIN'): f=plain(f)
    sim('reset',b''); t=time.time(); r=subprocess.run([B,'--folder','s3://'+lake,'--file',f],capture_output=True,text=True); assert r.returncode==0,r.stderr[-300:]; return time.time()-t
rows=[]; only=sys.argv[4].split(',') if len(sys.argv)>4 else None
for f in sorted(glob.glob(qd+'/*.sql')):
    n=os.path.basename(f)[:-4]
    if only and n not in only: continue
    q=open(f).read(); o=min(ours(f) for _ in range(int(os.environ.get("N","2")))); so=stats(); d=min(duck(q) for _ in range(int(os.environ.get("N","2")))); sd=stats()
    rows.append((n,o*1e3,d*1e3,so,sd))
if rows: print('counters',rows[0][3])
k=lambda s,*n: next((s[x] for x in n if x in s),0)
R=lambda s:k(s,'reads','gets','requests'); Y=lambda s:k(s,'read_bytes','bytes','bytes_sent')/1e6
print(f'total ours {sum(r[1] for r in rows):.0f} duck {sum(r[2] for r in rows):.0f} ms; requests {sum(R(r[3]) for r in rows)} {sum(R(r[4]) for r in rows)}; MB {sum(Y(r[3]) for r in rows):.0f} {sum(Y(r[4]) for r in rows):.0f}')
for r in sorted(rows,key=lambda r:-r[1]/r[2])[:14]: print(f'{r[0]} {r[1]:.0f}/{r[2]:.0f} ms, requests {R(r[3])}/{R(r[4])}, MB {Y(r[3]):.1f}/{Y(r[4]):.1f}')
print('most extra bytes:',' '.join(f'{r[0]} {Y(r[3]):.1f}/{Y(r[4]):.1f}' for r in sorted(rows,key=lambda r:Y(r[4])-Y(r[3]))[:8]))
