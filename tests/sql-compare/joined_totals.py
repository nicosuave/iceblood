# joined_totals.py BIN SEED N: rows with totals over their whole partitions, which are grouped apart and joined to the rows,
# against DuckDB. Counts the queries for which it was.
import sys,random,subprocess,duckdb,csv,io,os,tempfile
from concurrent.futures import ThreadPoolExecutor
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
D=tempfile.TemporaryDirectory(); F=[]
for n,(rows,few) in enumerate([(5000,5),(5000,700),(300,4),(0,3),(5000,4000)]):
    F.append(f'{D.name}/r{n}.parquet')
    c.execute(f"select setseed({(seed%100)/100})")
    c.execute(f"""copy (select i id, if(random()<.1,null,(random()*{few})::int) k, if(random()<.1,null,'t'||(random()*{few})::int) s,
        case when random()<.1 then null when random()<.1 then 'nan'::double when random()<.1 then -0.0 else (random()*{few})::int::double end f,
        if(random()<.2,null,(random()*200-100)::int) m, if(random()<.2,null,(random()*1000)::decimal(9,2)) d, repeat('w'||i,(random()*4)::int) w,
        date '2024-01-01'+(random()*9)::int t from range({rows}) x(i)) to '{F[-1]}' (row_group_size 2048)""")
A=['sum(m)','count(*)','avg(m)','min(id)','max(m)','count(m)','max(w)','sum(d)','avg(d)','min(t)','stddev(m)','var_pop(m)','sum(m) filter (where m>0)','count(*) filter (where s is null)','bit_xor(id)','bit_or(m)',
   'first(id order by id)','max(f)']+['count(distinct m)','count(distinct s)','count(distinct f)','sum(distinct m)','avg(distinct m)','count(distinct w) filter (where m>0)','count(distinct d)','max(distinct m)']
# '' is no partition: a total of all rows is one value.
K=['','','','k','s','f','t','k%3','s,k','t,s','f,t','k,f','lower(s)','k*0','m>0']
W=['m>0','k is not null',"s<>'t1'",'id%3<>0','t>\'2024-01-04\'','k<3','id<0']
def gen():
    p=R.choice(K); n=R.randint(1,3)
    ps=[p]*n if R.random()<.8 else [R.choice(K) for _ in range(n)]
    v=[]
    for i,x in enumerate(ps):
        o=R.choice(['']*8+[' order by id',' order by id rows between unbounded preceding and unbounded following']); a=f"{R.choice(A)} over ({'partition by '+x if x else ''}{o})"
        if not x and R.random()<.2: a=R.choice(['row_number()','lag(id)','sum(m)'])+' over (order by id)'
        v.append(f"{R.choice([a,a,f'm-{a}',f'{a} is null']) if a[0] in 'sac' and 'filter' not in a and 'd)' not in a else a} v{i}")
    w=' where '+' and '.join(R.sample(W,R.choice([1,1,2]))) if R.random()<.4 else ''
    q=f"select {R.choice(['id','id,w','id,k,s','id,w,m,f','id,d,t'])}, {', '.join(v)} from '{R.choice(F)}'{w}"
    # Groups of doubles whose last digits differ aren't the same.
    z=R.choice([0,1,3,4,6,7,8] if any(a in x for a in ('stddev','var','avg') for x in v) else range(10))
    if z==0: q=f"select id, v0 from ({q}) where v0 is not null"
    if z==1: q=f"select a.*, b.v0 z from ({q}) a join (select id, v0 from ({q})) b using (id) where a.id%5=1"
    if z==2: q=f"select *, count(*) over (partition by v0) c from ({q})"
    if z==3: q=f"select * from ({q}) where id in (select id*7 from '{F[2]}')"
    if z==4: q=f"select * from ({q}) order by id desc limit {R.choice([0,3,50])} offset {R.choice([0,2])}"
    if z==5: q=f"select v0, count(*), min(id) from ({q}) group by v0"
    if z==6: q=f"select * from ({q}) union all select * from ({q})"
    if z==9: q=f"select distinct {', '.join([x for x in ps if x]+v)} from"+q.split(' from ')[1]
    if z==7: q=f"with r as ({q}) select id, v0, (select count(*) from r) n from r"
    return q
def norm(v):
    if v is None or v in ('NULL',''): return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: x='%.7g'%(float(v)*(1+1e-9)); return '0' if x=='-0' else x
    except (ValueError,TypeError): return str(v).lower()
def run(q,*o):
    return subprocess.run([B,'--no-init','--workers',str(1+len(q)%4),*o,q],capture_output=True,text=True)
ok=bad=skip=twice=0; Q=[]
for i in range(N):
    q=gen()
    try: Q.append((q,sorted([norm(v) for v in x] for x in c.execute(q).fetchall())))
    except duckdb.Error: skip+=1
with ThreadPoolExecutor(3) as pool: ran=list(pool.map(lambda x: (run(x[0],'--stats'),run(x[0],'--stats','--without','whole-windows')),Q))
scans=lambda r: ('\n'+r.stdout+'\n'+r.stderr).count('\nscan ')
for (q,want),(r,plain) in zip(Q,ran):
    got=sorted([norm(v) for v in x or ['']] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]); twice+=scans(r)>scans(plain)
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-300:] if r.returncode else '',[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'skipped',skip,'joined',twice)
sys.exit(bool(bad))
