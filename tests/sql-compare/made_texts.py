# made_texts.py BIN SEED N: GROUP BY of texts that are made from columns, which are grouped first where they have few values,
# against DuckDB. Counts the queries for which they were.
import sys,random,subprocess,duckdb,csv,io,tempfile
from concurrent.futures import ThreadPoolExecutor
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
D=tempfile.TemporaryDirectory(); F=[]
for n,(rows,few) in enumerate([(60000,7),(60000,300),(20000,2),(900,3),(0,3),(60000,30000)]):
    F.append(f'{D.name}/r{n}.parquet')
    c.execute(f"select setseed({(seed%100)/100})")
    c.execute(f"""copy (select i id, if(random()<.1,null,(random()*{few}-1)::int) a, if(random()<.1,null,(random()*9)::int) b,
        case when random()<.1 then null when random()<.1 then '' else 't'||(random()*{few})::int end s, if(random()<.1,null,chr(97+(random()*5)::int)) u,
        date '2024-01-01'+(random()*9)::int d, random()<.5 o, (random()*4)::int::decimal(5,2) e, case when random()<.2 then -0.0 else (random()*3)::int::double end f,
        if(random()<.2,null,(random()*200-100)::int) m, if(random()<.3,null,(random()*9)::int/4) x, repeat('w'||i,(random()*3)::int) w
        from range({rows}) z(i)) to '{F[-1]}' (row_group_size 20000)""")
K=["concat(a,'-',s)","a||'-'||b","s||u","'c'||a","a::varchar","concat(u,b)","concat(u,s,b)","strftime(d,'%Y-%m')","strftime(d,'%d')||u","o||'/'||a","concat(e,u)","concat(f,u)","upper(s)||b","lpad(b::varchar,3,'0')",
   "case when b>3 then concat(b,u) else u end","coalesce(a||s,'none')","concat(d,o)","left(s||u,2)","concat(a%3,u)","a||b||u||d||o"]
P=['a','b','s','u','b%3','d','o','f','upper(u)']
A=['count(*)','count(m)','sum(m)','min(m)','max(w)','avg(m)','avg(x)','sum(x)','min(s)','max(d)','sum(e)','avg(e)','avg(e*m)','count(*) filter (where m>0)','avg(m) filter (where m>90)','sum(x) filter (where b=1)','max(m) filter (where false)','count(distinct b)','bit_xor(id)','min(f)','avg(b)']
W=['m>0','a is not null',"s<>'t1'",'b<3','o','id%7=0','id<0',"d>'2024-01-05'"]
def gen():
    k=[R.choice(K)]+[R.choice(K+P*2) for _ in range(R.choice([0,0,0,1,1,2]))]; R.shuffle(k)
    a=R.sample(A[:17] if R.random()<.85 else A,R.choice([0,1,1,2,3])); f=R.choice(F[:3]*3+F)
    w=' where '+' and '.join(R.sample(W,R.choice([1,1,2]))) if R.random()<.4 else ''
    src=f"'{f}'{w}"
    z=R.randrange(12)
    if z==0: src=f"(select * from '{f}' p join (values (0,'x'),(1,'y'),(3,null)) v(vb,vn) on p.b=v.vb) z{w}"; k[0]=R.choice(["concat(vn,a)","vn||u",k[0]])
    q=f"select {', '.join(f'{x} k{i}' for i,x in enumerate(k))}{''.join(f', {x} v{i}' for i,x in enumerate(a))} from {src} group by {', '.join(str(i+1) for i in range(len(k)))}"
    if z==1: q+=' having count(*)>40'
    if z==2: q=f"select count(*), count(k0), min(k0), max(k0) from ({q})"
    if z==3 and a: q+=f" order by {len(k)+1} desc nulls last, {', '.join(str(i+1) for i in range(len(k)))} limit 7"
    if z==4: q=f"select p.*, r.s from ({q}) p join (select distinct s from '{F[0]}') r on p.k0=r.s||'a'"
    if z==5: q=q.replace(' from ',' , row_number() over (order by count(*), '+', '.join(k)+') from ',1) if a and len(k)==1 else q
    if z==6: q=f"select * from ({q}) where k0 is not null and k0::varchar like '%1%'"
    if z==7: q=f"{q} union all {q}"
    return q
def norm(v):
    if v is None or v=='NULL': return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: x='%.8g'%(float(v)*(1+1e-11)); return '0' if x=='-0' else x
    except (ValueError,TypeError): return str(v).lower()
def run(q,*o): return subprocess.run([B,'--no-init','--workers',str(1+len(q)%4),*o,q],capture_output=True,text=True)
ok=bad=skip=first=0; Q=[]
for i in range(N):
    q=gen()
    try: Q.append((q,sorted([norm(v) for v in x] for x in c.execute(q).fetchall())))
    except duckdb.Error: skip+=1
with ThreadPoolExecutor(3) as pool: ran=list(pool.map(lambda x: (run(x[0]),run('explain analyze '+x[0]) if len(x[0])%4==0 else None),Q))
for (q,want),(r,told) in zip(Q,ran):
    got=sorted([norm(v) for v in x or ['']] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]); first+=told is not None and (told.stdout+told.stderr).count('into groups by')>1
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-300:] if r.returncode else '',[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'skipped',skip,'grouped first, of a quarter',first)
sys.exit(bool(bad))
