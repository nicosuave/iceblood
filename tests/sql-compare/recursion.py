"""recursion.py BIN SEED N: random recursive queries whose steps make a few rows each, which take their registers over from one step to the
next (exec/spare.blood), against DuckDB: arithmetic, nulls, texts, decimals and doubles, CASE, joins with a small table, aggregates of a step."""
import random,subprocess,sys,csv,io,duckdb,tempfile
from concurrent.futures import ThreadPoolExecutor
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); D=tempfile.TemporaryDirectory(); F=f'{D.name}/g.parquet'
c.execute(f"select setseed({seed%100/100})"); c.execute(f"copy (select i id, if(random()<.1,null,(random()*i)::int) up, if(random()<.2,null,'n'||(random()*20)::int) s, (random()*100)::decimal(9,2) d from range(400) t(i)) to '{F}'")
# An expression for the next value of each column: a number, a text, a decimal, a double.
X=['x+1','x*3%101','if(i%3=0,null,x)','coalesce(x,i)','case when x>50 then x-50 else x+i end','nullif(x,7)','-x','x+length(t)','i']
T=["t","left(t||i,8)","if(i%4=1,null,t)","coalesce(t,'none')","upper(t)","case when i%2=0 then 'even' else t end","'c'||x","replace(t,'1','2')","reverse(t)"]
M=['m','m+1.25','round(m,1)','if(x>3,m,null)','coalesce(m,0.5)','abs(m-i)']
Y=['y*1.5','y+x','sqrt(abs(y))','if(i%5=0,null,y)','coalesce(y,1)','y/2']
def num(e): return f'({e})::bigint'
def gen():
    n=R.choice([3,20,60,150]); z=R.randrange(5); w=R.choice(['','',f' and coalesce(x,0)<>{R.randrange(60)}',' and (t is null or length(t)<30)'])
    step=f"select i+1, {num(R.choice(X))}, {R.choice(T)}, ({R.choice(M)})::decimal(18,2), ({R.choice(Y)})::double"
    base="select 0, 5::bigint, 'a'::varchar, 1.5::decimal(18,2), 2.0::double"
    if z==1: base+=" union all select 0, null, null, null, null"
    if z==2: step=f"select i+1, {num(R.choice(['g.id','g.up','x+g.id']))}, {R.choice(['g.s','t','coalesce(g.s,t)'])}, ({R.choice(['m','g.d','m+g.d'])})::decimal(18,2), y"; src=f"r {R.choice(['','left '])}join '{F}' g on g.id=(x*7+i)%400"
    elif z==3: src=f"r join '{F}' g on g.up=x"; step="select i+1, g.id, coalesce(g.s,t), g.d::decimal(18,2), y"; n=min(n,20); w+=' and i<4'
    else: src='r'
    if z==4: step="select max(i)+1, sum(x)::bigint, min(t), max(m)::decimal(18,2), avg(y)"; w+=''; return f"with recursive r(i,x,t,m,y) as ({base} union all select * from ({step} from r where i<{n}{w}) q(a,b,c,d,e) where a is not null) select * from r"
    return f"with recursive r(i,x,t,m,y) as ({base} union {R.choice(['all','all',''])} {step} from {src} where i<{n}{w}) select {R.choice(['*','*','count(*),sum(x),min(t),max(t),sum(m)'])} from r"
def norm(v):
    if v is None or v in ('NULL',''): return 'NULL'
    try: x='%.7g'%float(v); return '0' if x=='-0' else x
    except (ValueError,TypeError): return str(v)
def run(q): return subprocess.run([B,'--no-init','--workers',str(1+len(q)%3),q],capture_output=True,text=True,timeout=60)
Q=[]; both=0
for _ in range(N):
    q=gen()
    try: Q.append((q,sorted([norm(v) for v in x] for x in c.execute(q).fetchall())))
    except duckdb.Error as e: Q.append((q,None))
bad=0
with ThreadPoolExecutor(3) as pool: ran=list(pool.map(lambda x: run(x[0]),Q))
for (q,want),r in zip(Q,ran):
    got=None if r.returncode else sorted([norm(v) for v in x or ['']] for x in list(csv.reader(io.StringIO(r.stdout)))[1:] if not (x and x[0].startswith('time_us')))
    both+=got is None and want is None
    if got!=want: bad+=1; print('BAD',q,r.stderr[-200:],[x for x in got or [] if x not in (want or [])][:2],[x for x in want or [] if x not in (got or [])][:2],flush=True)
print(f'{N} queries, {bad} bad, {both} refused by both'); sys.exit(bad>0)
