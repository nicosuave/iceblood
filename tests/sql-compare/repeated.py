# repeated.py BIN SEED N: queries that write the same grouping out twice, or almost, against DuckDB.
from place import TESTS
import sys,random,subprocess,duckdb,csv,io,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
for t in ('t1','t2','t3','t4','t5'): c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
F=['{a}.g<3',"{a}.s<>'b'","{a}.s in ('a','ab','zed')",'{a}.m>0','{a}.x is not null','{a}.id%3=0','{a}.k between 3 and 200','({a}.g=1 or {a}.m<0)']
A=['sum({a}.m)','count(*)','avg({a}.m)','min({a}.id)','max({a}.m)','count(distinct {a}.g)','count({a}.x)','sum({a}.m) filter (where {a}.g>1)','max({a}.s)']
V=['select avg(m) from {t}','select max(m)*0.1 from {t} where g=1','select min(id) from {t}','select count(*)/50 from {t} where g<3']
def spec():
    # What a grouping is made of, so that a second one can differ in one thing.
    return dict(t=R.choice(['t1','t2','t3','t5']),j=R.choice([None,None,'t1','t2']),f=R.sample(F,R.choice([0,1,1,2])),k=R.choice(['k','g','s','k,g']),aggs=R.sample(A,2),
        v=R.choice([None,None,*V]),h=R.choice(['>','<','>=']),e=R.choice([None,None,None,V[0]]))
def write(p,a):
    # The names of tables inside differ between the two.
    ks=p['k'].split(','); w=[x.format(a=a) for x in p['f']]
    fr=f"{p['t']} {a}"
    if p['j']: fr+=f", {p['j']} {a}j"; w+=[f"{a}.k={a}j.k",f"{a}j.id<60"]
    if p['e']: w.append(f"{a}.m > ({p['e'].format(t=p['t'])})")
    q=f"select {', '.join(f'{a}.{x} {x}{i}' for i,x in enumerate(ks))}, {', '.join(f'{x.format(a=a)} v{i}' for i,x in enumerate(p['aggs']))} from {fr}"
    if w: q+=' where '+' and '.join(w)
    q+=' group by '+', '.join(f'{a}.{x}' for x in ks)
    if p['v']: q+=f" having {p['aggs'][0].format(a=a) if 'max({a}.s)'!=p['aggs'][0] else 'count(*)'} {p['h']} ({p['v'].format(t=p['t'])})"
    return q,[f'{x}{i}' for i,x in enumerate(ks)]
def gen():
    p=spec(); o=dict(p)
    if R.random()<.35:
        what=R.choice(['f','aggs','v','t','h','e']); o[what]=spec()[what]
    (x,ks),(y,_)=write(p,'a'),write(o,'b'); on=' and '.join(f'x.{k}=y.{k}' for k in ks)
    way=R.randrange(10)
    k=ks[0]
    # One of the two is below a grouping of its own.
    if way==6: return f"select x.*, z.a from ({x}) x, (select {k}, max(v0) a, count(*) n from ({y}) group by {k}) z where x.{k}=z.{k}"
    if way==7: return f"select z.a, w.a from (select {k}, max(v0) a from ({x}) group by {k}) z, (select {k}, min(v1) a from ({y}) group by {k}) w where z.{k}=w.{k}"
    # The groupings around them are the same as well, and one reads the inner one again.
    if way==8: return f"select z.a, w.a, (select count(*) from ({x})) from (select {k}, max(v0) a from ({x}) group by {k}) z, (select {k}, max(v0) a from ({y}) group by {k}) w where z.{k}=w.{k}"
    if way==9: return f"select max(a) from (select {k}, max(v0) a from ({x}) group by {k}) union all select count(*) from (select {k}, max(v0) a from ({y}) group by {k}) where a is not null"
    if way==0: return f"select x.*, y.v0, y.v1 from ({x}) x, ({y}) y where {on}"
    if way==1: return f"select x.*, y.v1 from ({x}) x left join ({y}) y on {on} and y.v0 is not null"
    if way==2: return f"select x.v0, y.v0, x.r from (select *, rank() over (order by {', '.join(ks)}) r from ({x})) x, (select *, rank() over (order by {', '.join(k+' desc' for k in ks)}) r from ({y})) y where x.r=y.r"
    # A union of texts and numbers is another matter.
    if way==3 and p['aggs']==o['aggs']: return f"{x} union all {y}"
    if way==4: return f"select count(*), (select max(v0) from ({x})), (select max(v0) from ({y})) from t1"
    return f"select x.{ks[0]}, x.v0 from ({x}) x, t2 d where x.{ks[0]}=d.{ks[0][:-1]} and d.id<9 and exists (select 1 from ({y}) y where {on} and y.v1 is not null)"
def norm(v):
    if v is None or v in ('NULL',''): return 'NULL'
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v).lower()
ok=bad=skip=shared=0
for i in range(N):
    q=gen()
    try: want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: skip+=1; continue
    run=lambda *o: subprocess.run([B,*o,*os.environ.get('OPTS','').split(),'--folder',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    r=run(); shared+='shared' in run('--explain').stdout
    got=sorted([norm(v) for v in x] for x in [x for x in csv.reader(io.StringIO(r.stdout))][1:])
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-300:] if r.returncode else '',[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'skipped',skip,'shared',shared)
sys.exit(bool(bad))
