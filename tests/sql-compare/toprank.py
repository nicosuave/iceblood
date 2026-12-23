# Windows of which only low ranks are kept. BIN SEED N
from place import TESTS
import sys,random,subprocess,duckdb,csv,io,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
for t in ['t1','t2','t3','t4','t5']: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
SRC=['(select * from t3 union all select * from t5)','(select * from t3 union all select * from t5)','(select a.* from t3 a join t5 b on a.k=b.k)','(select * from t3 where g<>1 union all select * from t3 union all select * from t1)','t3','t1','t4']
def gen():
    part=C([[],['g'],['s'],['b'],['g','s'],['k'],['g','b'],['d'],['id'],['x']]); tail=C([[],['id'],['id'],['m','id']])
    keys=[k for k in [C(['k','m','x','s','d','ts','id','g','m*k','id%7','sum(m)'])] if k!='sum(m)' or 1]
    src=C(SRC); agg=keys[0]=='sum(m)'
    if agg: src=f"(select g,s,b,k,d,x,sum(m) as id,sum(m) as m, count(*) as n from {src} group by g,s,b,k,d,x)"; keys=['m']; tail=C([[],['k'],['x','k']])
    o=lambda k:k+C(['',' desc'])+C(['',' nulls first',' nulls last'])
    w='('+(f"partition by {', '.join(part)} " if part else '')+'order by '+', '.join(o(k) for k in keys+[t for t in tail if t not in keys])+')'
    n=C([1,1,2,3,5,10,50,100,1000]); f=C(['rank','rank','rank','row_number'])
    uniq=not agg and 'id' in keys+tail and src in('t1','t3','t4')
    if f=='row_number' and not uniq: more=[]; cols=part+keys
    else: more=[x for x in ['count(*)','sum(k)','dense_rank()','min(s)','last_value(g)' if uniq else 'max(k)','lag(k)' if uniq else 'count(m)', 'sum(k) over (order by g)' if R.random()<.3 else 'max(id)'] if R.random()<.2]; cols=part+keys+tail+(['id'] if f=='rank' else [])
    calls=[f"{f}() over {w} rk"]+[f"{x if 'over' in x else x+' over '+w} z{i}" for i,x in enumerate(more)]
    p=C([f'rk<={n}',f'rk<={n}',f'rk<{n+1}',f'rk={n}',f'{n}>=rk',f'rk<={n} and k>2',f'rk between {max(n//2,1)} and {n}',f'rk<={n} or g=9',f'rk>{n} and rk<{n+9}'])
    # Which of several level rows gets a number is open, so nothing else may be asked of them.
    if f=='row_number' and not uniq: p=C([f'rk<={n}',f'rk<{n+1}',f'rk={n}'])
    cs=[x+f' c{i}' for i,x in enumerate(cols)]
    return f"select {', '.join(['c%d'%i for i in range(len(cs))]+['rk']+['z%d'%i for i in range(len(more))])} from (select {', '.join(cs+calls+['k','g'])} from {src} q) z where {p}"
def norm(v):
    if v is None or v=='NULL': return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v).rstrip('0') if ':' in str(v) and '.' in str(v) else str(v)
ok=bad=err=rows=0
for i in range(N):
    q=gen()
    try: want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: err+=1; print(str(e)[:150]) if err<3 else 0; continue
    r=subprocess.run([B,*os.environ.get('OPTS','').split(),'--warehouse',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    got=sorted([norm(v) for v in (x or [''])] for x in [x for x in csv.reader(io.StringIO(r.stdout))][1:]); rows+=len(want)>0
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-900:-300],[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'duckdb refused',err,'with rows',rows)
sys.exit(bool(bad))
