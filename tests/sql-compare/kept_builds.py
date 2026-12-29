"""Joins of every kind over a few filtered dimension tables, repeated in one process between inserts, deletes, updates, rollbacks,
commits, replaced tables and new columns, against DuckDB: a hash table that is kept for later queries must not outlive its snapshot.
Usage: kept_builds.py BIN SEED N [OPTION...]"""
import random,subprocess,sys,duckdb,tempfile
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); extra=sys.argv[4:]; R=random.Random(seed)
D=tempfile.TemporaryDirectory(); W=D.name+'/w'; c=duckdb.connect(); c.execute('create schema s')
def ex(q): c.execute(q)
pre=['create schema s']
def mk(name,n,parts):
    q=f"create table s.{name} as select case when i%37=0 then null else i end::bigint id, (i%{R.choice([5,9])})::int g, case when i%41=0 then null else 'k'||(i%{n//2}) end k, (date '2026-01-01'+(i%50)::int)::date d, (i%100)::decimal(9,2) m, 'long text number '||(i%{n//3}) t from range({n}) r(i)"
    return q
for t,n in (('a',200),('b',500),('f',20000)): 
    q=mk(t,n,''); pre.append(q); ex(q)
F=['g=1','g<3','k is not null',"k<'k3'","id>50","d<date '2026-01-20'","g in (1,2)","t like '%1%'","m>40","id is distinct from -1","k in ('k1','k2','k5')","id%3=0"]
def q():
    d=R.choice('ab'); o='f'
    k=R.choice(['id','id','k','t',('id','g'),('k','d'),'d'])
    ks=k if isinstance(k,tuple) else (k,)
    eq=' and '.join(f"o.{x} {'is not distinct from' if R.random()<.12 else '='} c.{x}" for x in ks)
    if R.random()<.15: eq=eq.replace('o.id','o.id+1')
    if R.random()<.1: eq=eq.replace('c.id','c.id*2')
    fl=R.choice(F[:R.choice([3,12])]); outs=R.sample(['c.g','c.k','c.t','c.m','c.d','c.id'],R.choice([1,2,3])); fo=R.choice(['o.g=2','o.id<900','o.id between 100 and 450','true',"o.d>date '2026-02-01'"])
    kind=R.choice(['inner']*5+['left','semi','anti','notin','mark','two','twice','group','cte','view','win'])
    agg='count(*), '+', '.join(R.choice(['min','max','count'])+f'({x})' for x in outs)
    if kind=='inner': return f"select {agg}, sum(o.id) from s.f o join s.{d} c on {eq} where c.{fl} and {fo}"
    if kind=='left': return f"select {agg}, sum(o.id) from s.f o left join (select * from s.{d} where {fl}) c on {eq} where {fo}"
    if kind=='semi': return f"select count(*), sum(o.id) from s.f o where exists(select 1 from s.{d} c where {eq} and c.{fl}) and {fo}"
    if kind=='anti': return f"select count(*), sum(o.id) from s.f o where not exists(select 1 from s.{d} c where {eq} and c.{fl}) and {fo}"
    if kind=='notin': return f"select count(*), sum(o.id) from s.f o where o.id not in (select id from s.{d} where {fl}) and {fo}"
    if kind=='mark': return f"select count(*), sum(case when o.id in (select id from s.{d} where {fl}) then 1 else 0 end) from s.f o where {fo}"
    if kind=='two': return f"select {agg}, max(e.k) from s.f o join s.{d} c on {eq} join s.b e on e.id=o.id where c.{fl} and {fo} and e.g=1"
    if kind=='twice': return f"select {agg}, max(e.k) from s.f o join s.{d} c on {eq} join s.{d} e on e.id=o.id where c.{fl} and {fo} and e.{fl}"
    if kind=='group': return f"select c.g, c.k, {agg} from s.f o join s.{d} c on {eq} where c.{fl} and {fo} group by all"
    if kind=='cte': return f"with c as (select * from s.{d} where {fl}) select {agg} from s.f o join c on {eq} where {fo}"
    if kind=='view': return f"select {agg} from s.f o join s.v{d} c on {eq} where {fo}"
    if kind=='win': return f"select c.id, c.k, c.t from s.f o join s.{d} c on {eq} where c.{fl} and o.id<{R.choice([90,300])}"
for d in 'ab':
    v=f"create view s.v{d} as select * from s.{d} where g<3"; pre.append(v); ex(v)
def dml():
    t=R.choice('aab'); x=R.randrange(500)
    r=R.random()
    if r<.3: return [f"insert into s.{t} select {x}+i, 1, 'k'||i, date '2026-01-05', 7, 'long text number '||i from range({R.choice([1,20])}) r(i)"]
    if r<.5: return [f"delete from s.{t} where id%{R.choice([7,50])}={x%7}"]
    if r<.7: return [f"update s.{t} set k='k'||g, g=g+1 where id<{x//4}"]
    if r<.8: return ['begin',f"delete from s.{t} where g=1",'Q','Q','rollback']
    if r<.88: return ['begin',f"insert into s.{t} values ({x},1,'k1',date '2026-01-02',3,'long text number 1')",'Q','commit','Q']
    if r<.94: return [f"drop view s.v{t}",f"drop table s.{t}",mk(t,R.choice([200,320]),''),f"create view s.v{t} as select * from s.{t} where g<{R.choice([2,4])}"]
    return [f"alter table s.{t} add column z{x} int",f"alter table s.{t} drop column z{x}"]
pool=[q() for _ in range(12)]; script=[]; 
def one(): return R.choice(pool) if R.random()<.85 else q()
for i in range(N):
    if R.random()<.12: 
        for s in dml(): script.append(one() if s=='Q' else s)
    else: script.append(one())
want=[]
def fmt(v): return 'NULL' if v is None else str(v).lower() if isinstance(v,bool) else str(v)
sep="select 'SEP' sep"
full=pre[:]
for s in script:
    full.append(s)
    if s[:6] in('select','with c'): full.append(sep); 
for s in script:
    r=c.execute(s)
    if s[:6] in('select','with c'): want.append((s,sorted(','.join(map(fmt,x)) for x in r.fetchall())))
p=subprocess.run([B,'--folder',W,'--workers','3',*extra],input=';\n'.join(full)+';',capture_output=True,text=True,timeout=300)
if p.returncode: sys.exit(p.stderr[-600:])
got=[]; cur=[]; 
for l in p.stdout.split('\n'):
    if l=='sep': continue
    if l=='SEP': got.append(cur); cur=[]; continue
    if l and l!='Success' and l!='Count' : cur.append(l)
bad=0
if len(got)!=len(want): print('COUNT',len(got),len(want)); bad+=1
for i,((s,w),g) in enumerate(zip(want,got)):
    g=sorted(g[-len(w):]) if w else []
    if g!=w:
        bad+=1
        if bad<4: print('BAD',i,s,'\n',g[:3],w[:3])
print(seed,len(want),'queries',bad,'bad'); sys.exit(bad>0)
