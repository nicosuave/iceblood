# Differential test of late materialization for filters on mark joins: OR of EXISTS and IN of varying selectivity over
# key columns, with other columns in the output, against DuckDB and --without screen. BIN SEED N. tiny.sh lowers SCREEN_ROWS.
from place import TESTS
import sys,random,subprocess,duckdb,csv,io
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
for t in ['t1','t3','t4']: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
def mark(n):
    t=C(['t1','t3','t4']); key=C(['k','k','id','g','b']); cut=C([f'id%{C([2,7,97,900])}=0',f'k<{C([2,10])}','true','false','m>0'])
    also=C(['','','',' and y.g=a.g',' and y.id=a.id',' and y.id<a.id'])
    if R.random()<.6: return f"{C(['','','not '])}exists (select 1 from {t} y where y.{key}=a.{key}{also} and {cut})"
    return f"a.{key} {C(['','','not '])}in (select {key} from {t} where {cut})"
def gen():
    t=C(['t1','t3','t4']); dim=R.random()<.6
    marks=[mark(i) for i in range(C([1,2,2,3]))]
    if R.random()<.3: marks.append(C(['a.m>90','a.s is null','a.k=3']))
    f=C([' or ',' or ',' or ',' and ']).join(f'({m})' for m in marks)
    if R.random()<.4: f=f"({f}) and {C(['a.id%3=1','a.m is not null','a.k>2','a.d is not null'])}"
    frm=f'{t} a'
    if dim: frm+=f" join (select g, count(*) n, max(k) top from {C(['t1','t3'])} where g%{C([1,2,3])}=0 group by g) d on a.g=d.g"
    if R.random()<.4: frm+=" left join (select k, min(id) low from t3 group by k) l on a.k=l.k"
    if R.random()<.5: return f"select count(*), sum(a.m), min(a.s), max(a.d), count(a.b){', sum(d.n), max(top)' if dim else ''} from {frm} where {f}"
    return f"select a.id, a.m, a.s, a.k, a.d{', d.n' if dim else ''} from {frm} where {f} order by {C(['a.id','a.id desc'])} limit {C([5,50,3000])}"
def norm(v):
    if v is None or v=='NULL': return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v)
def ours(q,*o):
    r=subprocess.run([B,*o,'--folder',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    return r,[[norm(v) for v in (x or [''])] for x in csv.reader(io.StringIO(r.stdout))][1:]
ok=bad=err=rows=0
for i in range(N):
    q=gen()
    try: want=[[norm(v) for v in x] for x in c.execute(q).fetchall()]
    except duckdb.Error as e: err+=1; print(str(e)[:150]) if err<3 else 0; continue
    rows+=len(want)>0 and want[0][0]!='0'
    for o in ([],['--without','screen']):
        r,got=ours(q,*o)
        if r.returncode or got!=want: bad+=1; print('BAD',o,q,r.stderr[-900:],got[:3],want[:3],len(got),len(want),flush=True); break
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'duckdb refused',err,'with rows',rows)
sys.exit(bool(bad))
