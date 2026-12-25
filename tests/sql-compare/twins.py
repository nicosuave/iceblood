# twins.py BIN SEED N: rows compared with an aggregate over like rows of the same table, against DuckDB.
from place import TESTS
import sys,random,subprocess,duckdb,csv,io,os,collections
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
for t in ('t1','t2','t3','t4','t5'): c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
def flt(a,n):
    F=[f'{a}.g<3',f"{a}.s<>'b'",f"{a}.s in ('a','ab','zed')",f'{a}.m>0',f"{a}.s like 'a%'",f'{a}.b',f'{a}.x is not null',f"{a}.d>=date '2023-12-01'",f'({a}.g=1 or {a}.m<0)',f'{a}.id%3=0',f'{a}.k between 3 and 200']
    R2=random.Random(n); return R2.sample(F,R2.choice([0,1,1,2]))
def gen():
    t=R.choice(['t3','t3','t5']); d=R.choice(['t1','t2','t3']); key=R.choice(['k','k','k','d','id']); dk='k' if key!='d' else 'd'
    n=R.randrange(10**6); same=flt('a',n); inner=flt('b',n)
    if R.random()<.25: inner=flt('b',n+1)
    if R.random()<.2: same.append(R.choice(['a.k>4','a.g=2','a.m<50']))
    if R.random()<.15: inner.append(R.choice(['b.k>4','b.g=2','b.m<50']))
    dim=R.choice([f'd.id<{R.randrange(1,12)}',f"d.s='a' and d.id<40",f'd.id in (3,5,8,{R.randrange(20)})',f'd.g=1 and d.id<30'])
    # More keys than are compared one by one, and still few of those in t5.
    if t=='t5' and R.random()<.4: d='t3'; dim=f'd.id%{R.choice([2,5,20])}=0'
    if R.random()<.4: d=f'(select distinct {dk}, min(g) g from {d} d where {dim} group by {dk})'; dim='true'
    agg=R.choice(['avg(b.m)','avg(b.x)','min(b.id)','max(b.m)*0.5','count(*)/2','sum(b.m)/3','count(b.s)','avg(b.id)']); lhs=R.choice(['a.m','a.x','a.id','a.g'])
    pick=R.choice(['count(*), sum(a.m), min(a.s)','a.id, a.m, a.s, a.d','count(*), max(a.x), sum(a.id)','a.id, a.k, d.g','sum(a.m)/7.0, count(a.ts)'])
    if R.random()<.5:
        # The inner rows have keys of a third table too, few or many.
        third=R.random()<.4; e=R.choice(['t1','t2','t3','t4']); more=[f"b.{R.choice(['g','id','k'])}=e.id",R.choice(['e.id<4','e.id%2=0','e.id>1','e.m>0' if e!='t4' else 'e.id<9'])] if third else []
        w=[f'a.{key}=d.{dk}',dim,*same,f"{lhs} {R.choice(['<','>','<=','<>'])} (select {agg} from {t} b{f', {e} e' if third else ''} where {' and '.join([f'b.{key}=a.{key}',*inner,*more])})"]
        q=f"select {pick} from {t} a, {d} d where "+' and '.join(w)
    else:
        extra=R.random()<.3; ks=[key]+(['g'] if extra else []); j=R.choice(['join','join','left join'])
        q=f"select {pick}{', z.v' if 'count' not in pick and 'sum' not in pick else ', max(z.v)'} from {t} a join {d} d on a.{key}=d.{dk} {j} (select {', '.join('b.'+x for x in ks)}, round({agg},4) v, count(*) n from {t} b {'where '+' and '.join(inner) if inner else ''} group by {', '.join('b.'+x for x in ks)}) z on {' and '.join(f'z.{x}=a.{x}' for x in ks)} where {' and '.join([dim,*same])}"
        if R.random()<.3: q+=f' and z.n>{R.randrange(4)}'
    return q
def norm(v):
    if v is None or v in ('NULL',''): return 'NULL'
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v).lower()
ok=bad=skip=shared=picked=0
for i in range(N):
    q=gen()
    try: want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: skip+=1; continue
    r=subprocess.run([B,'--stats',*os.environ.get('OPTS','').split(),'--folder',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    shared+='kept before' in r.stderr; picked+='looked up by key' in r.stderr
    got=sorted([norm(v) for v in x] for x in [x for x in csv.reader(io.StringIO(r.stdout))][1:])
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-300:] if r.returncode else '',[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'skipped',skip,'shared',shared,'by key',picked)
sys.exit(bool(bad))
