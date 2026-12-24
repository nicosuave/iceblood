# Differential test of aggregation over input sorted by its grouping key, or by one of several, with key ranges that several
# workers share, against DuckDB. BIN SEED N. tiny.sh lowers the sizes at which tables are partitioned and merged.
from place import TESTS
import sys,random,subprocess,duckdb,csv,io
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
for t in ['t1','t3','t4']: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
def gen():
    t=C(['t3']*8+['t1','t4'])
    # Runs of one to a few hundred rows a leading value, past the point where a run is given up, and some with nulls.
    lead=C(['id','id//2','id//4','id//4','id//9','id//40','id//300','id+k*0','-id','case when id%500=3 then null else id//3 end','id%1000'])
    keys=[lead]+R.sample(['k','g','b','s','d','id%3','m','id%70','x'],C([0,0,0,1,1,1,2,3])); R.shuffle(keys)
    src=C([f'{t}',f'{t}',f'(select * from {t} where id%{C([2,5])}<>1)',f'(select * from {t} union all select * from {t})',f'(select a.* replace (a.id*7+i as id) from {t} a, range(7) r(i))',f'(select a.* from {t} a join (select distinct g from t1) z on a.g=z.g)'])
    aggs=R.sample(['count(*)','sum(m)','min(s)','max(d)','count(k)','sum(id)','min(id)','max(m)','count(distinct k)'],C([1,2,3]))
    ks=[f'k{i}' for i in range(len(keys))]; vs=[f'v{i}' for i in range(len(aggs))]
    cols=', '.join([f'{e} {n}' for e,n in zip(keys+aggs,ks+vs)])
    having=C(['','','',' having count(*)>1',' having min(id)%3=0',f' having sum(m)>{C([-50,0,300])}',' having sum(id)<9000',' having sum(m) filter (where k=1)<=40',f' having count(*) filter (where k=1){C(["<1",">=1","=0"])}',' having count(k)=0'])
    q=f"select {cols} from {src} q group by {', '.join(map(str,range(1,len(keys)+1)))}{having}"
    if R.random()<.5: return f"select {', '.join(ks+vs)} from ({q}) z order by {', '.join(k+' nulls last' for k in ks)} limit {C([20,4000])}"
    return f"select count(*), {', '.join(f'min({v}), max({v})' for v in vs)}, {', '.join(f'count({k}), max({k})' for k in ks)} from ({q}) z"
def norm(v):
    if v is None or v=='NULL': return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v)
def ours(q):
    r=subprocess.run([B,'--folder',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    return r,[[norm(v) for v in (x or [''])] for x in csv.reader(io.StringIO(r.stdout))][1:]
ok=bad=err=rows=0
for i in range(N):
    q=gen()
    try: want=[[norm(v) for v in x] for x in c.execute(q).fetchall()]
    except duckdb.Error as e: err+=1; print(str(e)[:150]) if err<3 else 0; continue
    rows+=len(want)>0
    r,got=ours(q)
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-600:],got[:3],want[:3],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'duckdb refused',err,'with rows',rows)
sys.exit(bool(bad))
