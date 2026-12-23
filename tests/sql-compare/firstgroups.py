# The first groups by one of their keys, over scans, unions, filters and joins. BIN SEED N
from place import TESTS
import sys,random,subprocess,duckdb,csv,io,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
for t in ['t1','t2','t3','t4','t5']: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
SRC=['t1','t3','t3','t3','t4','t5','(select * from t3 where g<>1)','(select * from t3 where m%5<3)','(select * from t3 union all select * from t5)','(select a.* from t3 a join t5 b on a.k=b.k)','(select g,s,b,d,x,m,id,k+1 as k,ts from t3)']
def gen():
    ks=['k','m','x','s','d','ts','id','g','b']; keys=R.sample(ks,C([1,1,2,3])); first=keys[0]
    if R.random()<.15: keys[0]=first=C(['m%50','id//10','k*2',"s||'x'"])
    o=lambda k:k+C(['',' desc'])+C(['',' nulls first',' nulls last'])
    aggs=[x for x in ['count(*)','sum(m)','min(s)','max(k)','count(distinct g)','min(d)'] if R.random()<.35]
    lim=C([1,1,2,3,5,10,10,50,200]); off=C(['','','',f' offset {C([1,3,20])}'])
    where=C(['','','',' where k>3',' where s is not null',' where m%7<>2',' where id>500'])
    having=C(['']*6+[' having count(*)>1'])
    # A first key alone leaves ties open, so the others follow it.
    order=', '.join(o(k) for k in keys)
    cols=', '.join(f'{k} c{i}' for i,k in enumerate(keys))+''.join(f', {a} z{i}' for i,a in enumerate(aggs))
    if not aggs and R.random()<.5: return f"select distinct {', '.join(f'{k} c{i}' for i,k in enumerate(keys))} from {C(SRC)} q{where} order by {', '.join(f'c{i}'+C(['',' desc']) for i in range(len(keys)))} limit {lim}{off}"
    return f"select {cols} from {C(SRC)} q{where} group by {', '.join(keys)}{having} order by {order} limit {lim}{off}"
def norm(v):
    if v is None or v=='NULL': return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v).rstrip('0') if ':' in str(v) and '.' in str(v) else str(v)
ok=bad=err=rows=0
for i in range(N):
    q=gen()
    try: want=[[norm(v) for v in x] for x in c.execute(q).fetchall()]
    except duckdb.Error as e: err+=1; print(str(e)[:150]) if err<3 else 0; continue
    r=subprocess.run([B,*os.environ.get('OPTS','').split(),'--folder',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    got=[[norm(v) for v in (x or [''])] for x in csv.reader(io.StringIO(r.stdout))][1:]; rows+=len(want)>0
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-600:],[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'duckdb refused',err,'with rows',rows)
sys.exit(bool(bad))
