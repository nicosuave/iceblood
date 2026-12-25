# late_texts.py BIN SEED N: joins on a nearly unique number and a text, or that compare texts of both sides otherwise, against
# DuckDB. Counts the queries whose plan compared the text once the number had found the row.
import sys,random,subprocess,duckdb,csv,io,tempfile
from concurrent.futures import ThreadPoolExecutor
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); C=R.choice; c=duckdb.connect(); D=tempfile.TemporaryDirectory(); F=[]
# Numbers that repeat for some rows, texts that agree for most, differ for some and are null for some.
for n,(rows,off,twice) in enumerate([(90000,0,1),(90000,7,.95),(120000,-20,1),(3000,0,1)]):
    F.append(f'{D.name}/r{n}.parquet')
    c.execute(f"select setseed({(seed%89)/100})")
    c.execute(f"""copy (select if(random()<{twice},i,i-1)+{off} id, i%7 g, if(random()<.02,null,'https://ex.io/'||md5((i+{off}+(random()<.1)::int)::varchar)) u,
        if(random()<.02,null,'page/'||(i+(random()*1.1)::int)%{R.choice([90,70000])}) p, if(random()<.1,null,(random()*50)::int) m from range({rows}) x(i)) to '{F[-1]}' (row_group_size {R.choice([20000,65536])})""")
E=['a.u=b.u']*5+['a.u<>b.u','a.p=b.p','a.p<>b.p','a.u<b.u','a.u<=b.p','a.u is not distinct from b.u','a.u is distinct from b.u','a.u=b.u and a.p=b.p','(a.u=b.u or a.p=b.p)','(a.u=b.u or a.m=3)','a.u||\'\'=b.u','lower(a.u)=b.u',
   'coalesce(a.u,a.p)=coalesce(b.u,b.p)','a.u in (b.u,b.p)','not a.u=b.u','case when a.g>3 then a.u=b.u else a.p=b.p end','a.g=b.g and a.u=b.u']
K=['join']*5+['left join']*3+['right join','full join','semi join','anti join']
W=['a.m>20','a.g=3',"a.u>'https://ex.io/8'",'a.id<5000','a.id%10=1']
def gen():
    k,e=R.choice(K),R.choice(E); one=k in('semi join','anti join'); on=[f'a.id=b.id{R.choice(["","","","+1"])}',e]; R.shuffle(on)
    side=lambda: R.choice([f"'{R.choice(F[:3])}'"]*4+[f"'{F[3]}'",'t'])
    x,y=side(),side(); z=R.choice(['a.u','a.p']+([] if one else ['b.u','b.p'])); w=R.choice(W) if R.random()<.4 else 'true'
    f=f"from {x} a {k} {y} b on {' and '.join(on)}"; cte=f"with t as {R.choice(['','materialized '])}(select * from '{R.choice(F[:3])}' where g<>2) " if 't' in (x,y) else ''
    s=R.randint(0,5)
    if s==0: return cte+f"select count(*), count({z}), min({z}), max({z}), sum(a.m) {f} where {w}"
    if s==1: return cte+f"select {z} z, count(*) n {f} where {w} group by 1 order by n desc, z nulls last limit 20"
    if s==2: return cte+f"select a.id, a.u, {'a.p' if one else 'b.u, b.p'} {f} where {w} and a.id%50=1"
    if s==3: return cte+f"select count(distinct {z}), count(*) {f} where {w}"
    if s==4 and not one: return cte+f"select count(*), sum(b.m), min(d.u) {f} join '{F[3]}' d on d.id=b.id and d.u{R.choice(['=','<>'])}b.u where {w}"
    if s==5 and not one: return cte+f"select count(*), count(*) filter (where a.u=b.u), sum((b.u<>a.p)::int) {f} where {w}"
    n='' if R.random()<.5 else 'not '
    # Whether a row with the same number and another text exists.
    if R.random()<.6: on=[C(['a.id=b.id','a.id//2=b.id//2','a.id//30=b.id//30']),C(['a.u<>b.u','not a.u=b.u','b.p<>a.p','b.u<>a.u','a.p<>b.u'])]
    return cte+f"select count(*), sum(a.m), min(a.u) from {x} a where {w} and {n}exists (from {y} b where {' and '.join(on)})"
def norm(v):
    if v is None or v in ('NULL',''): return 'NULL'
    return str(v).lower()
def run(q,*o): return subprocess.run([B,'--no-init','--workers',str(1+len(q)%4),*o,q],capture_output=True,text=True)
def check(q):
    try: want=sorted([norm(v) for v in x] for x in c.cursor().execute(q).fetchall())
    except duckdb.Error as e: return q,None,str(e)[:200],False
    r=run(q,'--stats'); got=sorted([norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
    return q,r.returncode==0 and got==want,(r.stderr[-300:],got[:2],want[:2],len(got),len(want)),'a text that a join is on is compared' in r.stderr
with ThreadPoolExecutor(3) as pool: ran=list(pool.map(check,[gen() for _ in range(N)]))
for q,ok,why,_ in ran:
    if ok is False: print('BAD',q,*why,flush=True)
none=[why for _,ok,why,_ in ran if ok is None]
print(seed,'ok',sum(ok is True for _,ok,_,_ in ran),'bad',sum(ok is False for _,ok,_,_ in ran),'skipped',len(none),none[:1],'late',sum(l for *_,l in ran))
sys.exit(any(ok is False for _,ok,_,_ in ran))
