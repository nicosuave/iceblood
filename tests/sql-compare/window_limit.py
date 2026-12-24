# Differential test of limit pushdown into windows: ORDER BY partition key LIMIT n under filters of varying
# selectivity, against DuckDB and --without window-limit. BIN SEED N. The tables are below MIN_ROWS, so use a tiny.sh build.
from place import TESTS
import sys,random,subprocess,duckdb,csv,io
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
for t in ['t1','t3','t4']: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
WAY=['',' desc',' nulls first',' nulls last',' desc nulls first',' desc nulls last']
def gen():
    t=C(['t1','t3','t4']); key=C(['g','k','b','d','ts','id','x','s','k%7','m']); more=C([[],[],['g'],['b']])
    calls=[f"{C(['sum(m)','count(*)','max(k)','row_number()','min(s)','lag(k)','rank()'])} over (partition by {', '.join(more+['p'] if R.random()<.5 else ['p']+more)} order by {C(['id','id desc','m, id'])})" for _ in range(C([1,1,2,3]))]
    if R.random()<.1: calls.append('sum(m) over (partition by g order by id)')
    w=[f'z{i}' for i in range(len(calls))]
    inner=f"select {', '.join(['p','id','k','g']+[f'{x} {n}' for x,n in zip(calls,w)])} from (select *, {key} p from {t}) q"
    if R.random()<.5: inner=f"select p, id, k, g, {', '.join(w)}, k+1 more from ({inner}) y"
    f=C([f'{w[0]} > {C([0,3,50,10**9])}' if 'min(s)' not in calls[0] else f"{w[0]} > 'b'",f'k > {C([0,5,20])}',f'{w[-1]} is not null','id%97=3','true',f'k is null or {w[0]} is null'])
    off=C(['','','',f' offset {C([1,7])}'])
    tail='id'+C(['',' desc'])
    return f"select p, id, {', '.join(w)} from ({inner}) z where {f} order by p{C(WAY)}, {tail} limit {C([1,3,10,40])}{off}"
def norm(v):
    if v is None or v=='NULL': return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v).rstrip('0') if ':' in str(v) and '.' in str(v) else str(v)
def ours(q,*o):
    r=subprocess.run([B,*o,'--folder',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    return r,[[norm(v) for v in (x or [''])] for x in csv.reader(io.StringIO(r.stdout))][1:]
ok=bad=err=rows=0
for i in range(N):
    q=gen()
    try: want=[[norm(v) for v in x] for x in c.execute(q).fetchall()]
    except duckdb.Error as e: err+=1; print(str(e)[:150]) if err<3 else 0; continue
    rows+=len(want)>0
    for o in ([],['--without','window-limit']):
        r,got=ours(q,*o)
        if r.returncode or got!=want: bad+=1; print('BAD',o,q,r.stderr[-900:],got[:3],want[:3],len(got),len(want),flush=True); break
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'duckdb refused',err,'with rows',rows)
sys.exit(bool(bad))
