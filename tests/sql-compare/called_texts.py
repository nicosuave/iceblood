# called_texts.py BIN SEED N: results of text functions of one column as group, join and DISTINCT keys, over plain and
# dictionary pages, with NULLs, empty results and results longer than 64 KB, against DuckDB.
import csv,io,random,subprocess,sys,tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
D=tempfile.TemporaryDirectory(); F=[]
for n,(rows,few) in enumerate([(60000,60000),(60000,400),(30000,30000),(500,90),(0,1)]):
    F.append(f'{D.name}/r{n}.parquet')
    c.execute(f"select setseed({(seed%100)/100})")
    # A dictionary of one entry is given up, which leaves plain pages.
    c.execute(f"""copy (select i id, (random()*50)::int g, case when k%11=3 then null when k%17=5 then '' when k=6 and {n}=2 then repeat('long?',20000)
        else 'https://h'||(k%13)||'.example/p/'||(k%{37 if n%2 else 5003})||'?ref='||(k%71)||'&q='||k end u
        from (select i, (random()*{few})::int k from range({rows}) z(i))) to '{F[-1]}' (row_group_size 20000{', dictionary_size_limit 1' if n in (0,2) else ''})""")
K=["split_part(u,'?',1)","split_part(u,'/',3)","split_part(u,'&',-1)","split_part(u,'=',5)","regexp_extract(u,'ref=([0-9]+)',1)","regexp_extract(u,'p/([0-9]+)')","left(u,14)","right(u,2)",
   "reverse(left(u,12))","nullif(split_part(u,'/',5),'')","lpad(left(u,9),12,'*')","translate(left(u,12),'ht','ab')","substr(u,9,12)","upper(split_part(u,'?',1))","md5(left(u,12))",
   "regexp_replace(u,'[?].*','')","repeat(left(u,10),2)","split_part(u,'?',id%3+1)","left(u,g)","case when g>20 then split_part(u,'?',2) else split_part(u,'?',1) end","try_cast(right(u,1) as int)::varchar"]
A=["count(*)","count(u)","sum(g)","min(u)","max(id)","count(distinct g)","min(left(u,12))"]
W=["g>10","u like '%1%'","u is not null","id%5=0","split_part(u,'?',1)<>'x'"]
def gen():
    f=R.choice(F[:3]*3+F); k=R.sample(K,R.choice([1,1,1,2])); a=R.sample(A,R.choice([1,1,2])); w=' where '+R.choice(W) if R.random()<.4 else ''
    if R.random()<.2: k.append('g')
    z=R.randrange(8); src=f"'{f}'{w}"; t=', '.join(k); i=', '.join(str(j+1) for j in range(len(k)))
    if z==0: return f"select count(*), count(distinct {k[0]}), min({k[0]}), max({k[0]}) from {src}"
    if z==1: return f"select distinct {t} from {src}"
    if z==2: return f"select count(*), min(a.id), max(b.g) from '{f}' a join (select {k[0]} x, max(g) g from '{R.choice(F)}' group by 1) b on {k[0].replace('u,','a.u,').replace('(g','(a.g').replace('id%','a.id%').replace(',g)',',a.g)').replace('when g','when a.g')}=b.x"
    q=f"select {t}, {', '.join(a)} from {src} group by {i}"
    if z==3: q+=f" order by {len(k)+1} desc nulls last, {i} limit 9"
    return q
def norm(v): return 'NULL' if v is None or v=='NULL' else str(v)
def run(q): return subprocess.run([B,'--no-init','--workers',str(1+len(q)%4),q],capture_output=True,text=True)
csv.field_size_limit(1<<24); skip=bad=0; Q=[]
for _ in range(N):
    q=gen()
    try: Q.append((q,sorted([norm(v) for v in x] for x in c.execute(q).fetchall())))
    except duckdb.Error as e: skip+=1; print('SKIPPED',q[:200],str(e)[:120])
with ThreadPoolExecutor(3) as pool: ran=list(pool.map(lambda x: run(x[0]),Q))
for (q,want),r in zip(Q,ran):
    got=sorted([norm(v) for v in x or ['']] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-300:],str([x for x in got if x not in want][:2])[:200],str([x for x in want if x not in got][:2])[:200],len(got),len(want))
print(seed,'ran',len(Q),'bad',bad,'skipped',skip)
sys.exit(bool(bad))
