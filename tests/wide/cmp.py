# cmp.py BIN LAKE DIR [OPTIONS]: answers of iceblood and DuckDB; ties at a LIMIT are settled by running without it
import duckdb,subprocess,sys,glob,os,csv,io,re,datetime
b,lake,d=sys.argv[1:4]; opts=sys.argv[4:]
con=duckdb.connect(); con.execute("set threads=4; set memory_limit='6GB'")
for t in os.listdir(lake):
    if os.path.isdir(f'{lake}/{t}/data'): con.execute(f"create view {t} as from '{lake}/{t}/data/**/*.parquet'")
def num(x):
    try: return float(x)
    except: return None
def txt(v): return 'NULL' if v is None else ('true' if v is True else 'false' if v is False else str(v))
def same(a,b):
    if a==b: return True
    x,y=num(a),num(b)
    return x is not None and y is not None and abs(x-y)<=1e-9*max(1,abs(x),abs(y))
def duck(q): return [[txt(v) for v in r] for r in con.execute(q).fetchall()]
def ice(q):
    p=subprocess.run([b,'--warehouse',lake,*opts,q],capture_output=True,text=True,timeout=120)
    if p.returncode or 'time_us' not in p.stderr: raise Exception(p.stderr.strip()[-300:] or f'rc {p.returncode}')
    return [r for r in csv.reader(io.StringIO(p.stdout))][1:]
def eq(a,b): return len(a)==len(b) and all(len(x)==len(y) and all(map(same,x,y)) for x,y in zip(a,b))
def key(r): return [f'{num(v):.5g}' if num(v) is not None else v for v in r]
def anyeq(a,b): return eq(sorted(a,key=key),sorted(b,key=key))
from concurrent.futures import ThreadPoolExecutor
c=dict(ok=0,tie=0,bad=0,refused=0,duck=0,empty=0)
for f in sorted(glob.glob(d+'/*.sql')):
    n=os.path.basename(f)[:-4]; q=open(f).read().strip().rstrip(';')
    try: x=duck(q)
    except Exception as e: c['duck']+=1; print(n,'DUCKDB',str(e)[:120].replace('\n',' ')); continue
    if not x: c['empty']+=1
    try: g=ice(q)
    except subprocess.TimeoutExpired: c['bad']+=1; print(n,'TIMEOUT',flush=True); continue
    except Exception as e: c['refused']+=1; print(n,'REFUSED',str(e).replace('\n',' ')[:250],flush=True); continue
    if eq(g,x) or anyeq(g,x): c['ok']+=1; continue
    q2=re.sub(r'\blimit\s+\d+\s*$','',q,flags=re.I)
    if q2!=q and len(g)==len(x):
        try:
            if anyeq(ice(q2),duck(q2)): c['tie']+=1; continue
        except Exception as e: print(n,'without limit:',str(e)[:100])
    c['bad']+=1; print(n,'DIFF',len(g),len(x),flush=True)
    for a,y in [(a,y) for a,y in zip(sorted(g,key=key),sorted(x,key=key)) if not eq([a],[y])][:2]: print('   ice ',a,'\n   duck',y)
print(d,c)
