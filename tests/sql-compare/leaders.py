# The first row of each partition, by row_number() = 1. Of rows that tie any will do, so each row must be one
# that DuckDB ranks first, and each partition must have one. BIN SEED N, with a build of tiny.sh for small tables.
from place import TESTS
import sys,random,subprocess,duckdb,csv,io,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
for t in ['t1','t2','t3','t4','t5']: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
COLS=['id','k','m','x','s','d','ts','g','b']
SRC=['t3']*6+['t1','t4','(select * from t3 where g<>1)','(select * from t3 where m%5<3)','(select id,k+1 as k,m,x,s,d,ts,g,b from t3)',"(select id,k,m,x,s||'x' s,d,ts,g+1 as g,b from t3)",'(select * from t3 union all select * from t5)']
def norm(v):
    if v is None or v=='NULL': return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v).rstrip('0') if ':' in str(v) and '.' in str(v) else str(v)
ok=bad=err=rows=0
for i in range(N):
    part=R.sample(['g','s','b','k','d','k%5','m%7','x'],C([1,1,1,2])); key=C(['k','m','x','d','ts','id','m*2','s'])
    if key in part: continue
    order=key+C(['',' desc'])+C(['',' nulls first',' nulls last']); keep=R.sample(COLS,C([0,1,2,4,9])); src=C(SRC)
    cols=[*part,key,*keep]; named=', '.join(f'{x} c{i}' for i,x in enumerate(cols)); outs=', '.join(f'c{i}' for i in range(len(cols)))
    where=C(['','','',' where k>3',' where s is not null',' where x is null or m%7<>2']); more=C(['']*5+[' and c0 is not null'])
    w=f"(partition by {', '.join(part)} order by {order})"
    # Joined by the partition, all of its rows stay or none.
    also=C(['']*2+[' join (select distinct k from t1 where k%3<>1) o on c0=o.k',' join (select distinct id from t4 where id<9) o on o.id=c0']) if part[0] in ('g','k','k%5','m%7') else ''
    q=lambda f,o,cond: f"select {o} from (select {named}, {f}() over {w} r from {src} q{where}) z{also} where {cond}{more}"
    test=C(['r = 1','r <= 1','r < 2','1 = r'])
    try: every=[[norm(v) for v in x] for x in c.execute(q('rank',outs,'r = 1')).fetchall()]
    except duckdb.Error as e: err+=1; print(str(e)[:150]) if err<3 else 0; continue
    mine=q('row_number',outs+', r',test)
    r=subprocess.run([B,*os.environ.get('OPTS','').split(),'--folder',f'{TESTS}/fuzz/lake',mine],capture_output=True,text=True)
    got=[[norm(v) for v in x] for x in csv.reader(io.StringIO(r.stdout))][1:]; n=len(part); rows+=len(every)>0
    want={tuple(x) for x in every}; parts=sorted({tuple(x[:n]) for x in every})
    wrong=[x for x in got if tuple(x[:-1]) not in want or x[-1]!='1']
    if r.returncode or wrong or sorted(tuple(x[:n]) for x in got)!=parts: bad+=1; print('BAD',mine,r.stderr[-600:],wrong[:2],len(got),len(parts),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'duckdb refused',err,'with rows',rows)
sys.exit(bool(bad))
