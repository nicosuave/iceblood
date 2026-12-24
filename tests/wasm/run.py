"""run.py WASM SET [--engine iceblood|plain|duckdb] [--queries 01,06] [--runs N] [--cold] [--latency MS] [--sync] [--check] [--ranges]

Runs a set of make.py's queries in headless Chromium and prints their times. `iceblood` reads the Iceberg tables, `plain` and
`duckdb` one Parquet file a table. --cold opens a new session for each run and counts what it takes to name the tables;
starting the module is never counted. --check compares the answers with native DuckDB's. --sync does without JSPI.
--ranges has DuckDB-Wasm read ranges rather than whole files, its default.
DUCKDB_WASM is the `dist` directory of @duckdb/duckdb-wasm, with a `duckdb.js` that bundles duckdb-browser.mjs."""
import argparse,base64,glob,math,os,re,sys
import duckdb,pyarrow as pa
from playwright.sync_api import sync_playwright
p=argparse.ArgumentParser(); p.add_argument('wasm'); p.add_argument('set'); p.add_argument('--engine',default='iceblood'); p.add_argument('--queries',default='')
p.add_argument('--runs',type=int,default=2); p.add_argument('--latency',type=float,default=0); p.add_argument('--connections',type=int,default=6); p.add_argument('--bundle',default='eh')
for f in ('cold','sync','check','ranges'): p.add_argument('--'+f,action='store_true')
a=p.parse_args()
import serve; serve.wasm,serve.latency,serve.dist=a.wasm,a.latency,os.environ.get('DUCKDB_WASM',''); root,seen,here=serve.root,serve.seen,serve.start()
tables=[os.path.basename(f)[:-8] for f in glob.glob(f'{root}/plain/{a.set}/*.parquet')]
used=lambda q:[t for t in tables if re.search(rf'\b{t}\b',q)]
def setup(q):
    if a.engine=='iceblood': return [f"CREATE SECRET (TYPE s3, KEY_ID 'x', SECRET 'y', REGION 'us-east-1', ENDPOINT '{here[7:]}', URL_STYLE 'path', USE_SSL false)"]
    if a.engine=='duckdb': return [f"create view {t} as from read_parquet('{here}/plain/{a.set}/{t}.parquet')" for t in (used(q) if q else tables)]
    return []
def worded(q):
    if a.engine!='plain' or not used(q): return q
    w=', '.join(f"{t} as (from '{here}/plain/{a.set}/{t}.parquet')" for t in used(q)); m=re.match(r'with\s+(?!recursive)',q,re.I)
    return f'with {w}, {q[m.end():]}' if m else f'with {w} {q}'
def same(x,y):
    if x is None or y is None: return x is y
    if isinstance(x,(int,float)) or hasattr(x,'as_tuple'): x,y=float(x),float(y); return math.isclose(x,y,rel_tol=1e-9,abs_tol=1e-6) or (x!=x and y!=y)
    return str(x)==str(y)
def rows(b):
    t=(pa.ipc.open_file if b[:6]==b'ARROW1' else pa.ipc.open_stream)(b).read_all(); return list(zip(*(c.to_pylist() for c in t.columns)))
def differs(got,want):
    if len(got)!=len(want): return f'{len(got)} rows, not {len(want)}'
    k=lambda r:[('' if v is None else f'{float(v):.6g}' if isinstance(v,(int,float)) or hasattr(v,'as_tuple') else str(v)) for v in r]
    for x,y in zip(sorted(got,key=k),sorted(want,key=k)):
        if not all(map(same,x,y)): return f'{x} is not {y}'
if a.check:
    native=duckdb.connect()
    for t in tables: native.execute(f"create view {t} as from '{root}/plain/{a.set}/{t}.parquet'")
bad=0; total=[]; files=sorted(glob.glob(f'{root}/queries/{a.set}/*.sql'))
if not files: sys.exit(f'no queries under {root}/queries/{a.set}: run make.py {a.set} with the same ICEBLOOD_TESTS')
with sync_playwright() as pw:
    page=serve.page(pw,here)
    page.evaluate("""() => { const w = new Worker('/page.js', { type: 'module' }), waits = new Map(); let n = 0
      w.onmessage = ({ data }) => { waits.get(data.id)(data); waits.delete(data.id) }
      window.ask = (op, arg) => new Promise((r) => { waits.set(++n, r); w.postMessage({ id: n, op, arg }) }) }""")
    def ask(op,arg=None):
        r=page.evaluate('([op,arg]) => ask(op,arg)',[op,arg])
        if 'error' in r: raise RuntimeError(r['error'])
        return r
    session={'connections':a.connections,**({'folder':f's3://lake/{a.set}'} if a.engine=='iceblood' else {}),**({'suspend':False} if a.sync else {})}
    ask('start',{'engine':'duckdb' if a.engine=='duckdb' else 'iceblood','session':session,'bundle':a.bundle,'ranges':a.ranges})
    def fresh(q): ask('open'); return sum(ask('query',s)['ms'] for s in setup(q))
    if not a.cold: fresh('')
    for f in files:
        n=os.path.basename(f)[:-4]; q=open(f).read().strip().rstrip(';')
        if a.queries and n not in a.queries.split(','): continue
        times=[]; seen.update(requests=0,bytes=0)
        try:
            for _ in range(a.runs):
                before=fresh(q) if a.cold else 0; r=ask('query',worded(q)); times.append(before+r['ms'])
        except RuntimeError as e:
            print(n,'FAILED',str(e)[:300],flush=True); bad+=1; fresh('') if not a.cold else None; continue
        why=None
        if a.check: why=differs(rows(base64.b64decode(r['ok'])),native.execute(q).fetchall()); bad+=why is not None
        total.append(times); print(n,*(f'{t:.0f}' for t in times),'ms,',f"{seen['requests']//a.runs} requests, {seen['bytes']/a.runs/1e6:.1f} MB",'DIFFERENT: '+why[:300] if why else '',flush=True)
print(f"{a.engine}: {len(total)} queries, first runs {sum(t[0] for t in total):.0f} ms, best {sum(min(t) for t in total):.0f} ms, geometric mean of best {math.exp(sum(math.log(min(t)) for t in total)/max(len(total),1)):.0f} ms, {bad} bad")
os._exit(bad>0)
