# Window calls of all kinds over the same or different orders. BIN SEED N
from place import TESTS
import sys,random,subprocess,duckdb,csv,io,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
for t in ['t1','t2','t3','t4','t5']: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
SRC=['t3','t5','t3','t1','t4','(select id, k%5 k, g, d, ts, m, x, s, b from t5)','(select id, k, g, d, ts, case when g=1 then m end m, x, s, b from t3)','(select id, k*400000000000000000 k, g, d, ts, m, x, s, b from t1)']
def over():
    part=C([[],['g'],['s'],['b'],['g','s'],['k'],['d'],['x'],['k%3']]); o=lambda k:k+C(['',' desc'])+C(['',' nulls first',' nulls last'])
    keys=[C(['k','m','x','s','d','ts','g','id'])]; uniq=R.random()<.6
    if uniq and 'id' not in keys: keys.append('id')
    p=f"partition by {', '.join(part)} " if part else ''
    if R.random()<.12: return f'({p})',False
    fr=C(['','','rows between unbounded preceding and current row','range between unbounded preceding and current row','rows between 2 preceding and 1 following','rows between unbounded preceding and unbounded following','rows between current row and unbounded following'])
    if fr.startswith('rows') and 'unbounded following' not in fr.replace('current row and unbounded following','') and not (uniq or keys==['id']): fr=''
    if fr.startswith('rows between current') and not (uniq or keys==['id']): fr=''
    return f"({p}order by {', '.join(o(k) for k in keys)} {fr})",uniq or keys==['id']
def call(w,u):
    a=C(['sum(k)','sum(m)','min(m)','max(k)','count(*)','count(m)','round(avg(m),4)','round(avg(k),4)','max(d)','min(ts)','max(s)','sum(g)','min(g)','max(m)','count(s)','min(id)','max(b)'])
    if u and 'following' not in w and 'rows' not in w and 'range' not in w: a=C([a,a,'row_number()','rank()','dense_rank()','lag(k)','lead(m)','first_value(s)','last_value(id)','ntile(3)'])
    elif ' order' in w or '(order' in w: a=C([a,a,a,'rank()','dense_rank()']) if 'rows' not in w and 'range' not in w else a
    if u and R.random()<.4: a=C(['lag(id, 3, -1)','lag(k, 2)','lag(s, 1)','lead(s, 2)','lead(d, 1, d)','lead(id, -2)','lag(m, 1, m)','lag(x, 40)','first_value(k)','first_value(m)','last_value(s)','last_value(d)','nth_value(k, 2)','nth_value(s, 3)','nth_value(x, 1)'])
    return a[:-3].replace('round(','round(',1)+f' over {w},4)' if a.startswith('round(') else f'{a} over {w}'
def norm(v):
    if v is None or v=='NULL': return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v).rstrip('0') if ':' in str(v) and '.' in str(v) else str(v)
ok=bad=err=0
for i in range(N):
    n=C([1,2,2,3,4]); ws=[over() for _ in range(C([1,1,2]))]
    q=f"select id, {', '.join(call(*C(ws))+f' z{i}' for i in range(n))} from {C(SRC)} q"
    try: want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: err+=1; print(str(e)[:150],q) if err<3 else 0; continue
    r=subprocess.run([B,*os.environ.get('OPTS','').split(),'--folder',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    got=sorted([norm(v) for v in (x or [''])] for x in [x for x in csv.reader(io.StringIO(r.stdout))][1:])
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-900:-300],[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'duckdb refused',err)
sys.exit(bool(bad))
