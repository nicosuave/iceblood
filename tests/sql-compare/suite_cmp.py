import duckdb,subprocess,csv,io,sys,glob,os,time,json
from concurrent.futures import ThreadPoolExecutor
binp,qdir,lake,pq=sys.argv[1:5]; only=sys.argv[5:]
con=duckdb.connect(); con.execute("set threads=4")
for d in sorted(glob.glob(pq+'/*')):
    n=os.path.basename(d).replace('.parquet','')
    con.execute(f"create view {n} as select * from read_parquet('{d if d.endswith('.parquet') else d+'/*.parquet'}')")
def num(x):
    try: return float(x)
    except: return None
def same(a,b):
    if a==b: return True
    x,y=num(a),num(b)
    if x is None or y is None: return False
    return abs(x-y)<=max(1e-9*max(abs(x),abs(y)),0.00005 if False else 1e-9)
ok=0;bad=[]
for q in sorted(glob.glob(qdir+'/*.sql')):
    n=os.path.basename(q)[:-4]
    if only and n not in only: continue
    text=open(q).read()
    t=time.time()
    try: exp=[["NULL" if v is None else ("true" if v is True else "false" if v is False else str(v)) for v in r] for r in con.execute(text).fetchall()]
    except Exception as e: print(n,'DUCK',str(e)[:150]); continue
    dt=time.time()-t
    try: p=subprocess.run([binp,'--warehouse',lake,'--repeat','2','--file',q],capture_output=True,text=True,timeout=120)
    except subprocess.TimeoutExpired: print(n,'TIMEOUT');bad.append(n);continue
    ms=[int(l[8:])/1000 for l in p.stderr.split('\n') if l.startswith('time_us=')]
    if p.returncode or not ms: print(n,'FAIL',p.stderr[-300:].strip()); bad.append(n); continue
    got=list(csv.reader(io.StringIO(p.stdout)))[1:]
    how='ordered'
    def eq(a,b): return len(a)==len(b) and all(len(x)==len(y) and all(same(u,v) for u,v in zip(x,y)) for x,y in zip(a,b))
    r=eq(got,exp)
    if not r:
        key=lambda r:[ (f"{num(v):.6g}" if num(v) is not None else v) for v in r]
        r=eq(sorted(got,key=key),sorted(exp,key=key)); how='any order'
    if r: ok+=1; print(f"{n} ok ({how}) rows={len(got)} first={ms[0]:.0f}ms again={ms[-1]:.0f}ms duckdb={dt*1000:.0f}ms")
    else:
        bad.append(n); print(n,'DIFF',len(got),len(exp))
        for a,b in list(zip(got,exp))[:2]: print('   got',a,'\n   exp',b)
print('ok',ok,'bad',bad)
sys.exit(bool(bad))
