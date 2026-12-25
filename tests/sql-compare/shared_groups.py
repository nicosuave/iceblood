# Differential test of groups by dense whole numbers that workers add up in one array (exec/ledger.blood), against DuckDB. BIN SEED N.
# Keys repeat far apart, may be null, have a few far outliers, or come in stretches; values may be null, or so large that sums need two words.
import sys,random,subprocess,duckdb,csv,io,os,tempfile
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); C=R.choice; c=duckdb.connect(); c.execute('set threads=2')
small='tiny' in B
def make(d):
    n=C([20000,60000] if small else [400000,900000,1500000]); g=C([n//2,n//4,n//10,n])
    typ=C(['integer','bigint','bigint','date','smallint' if g<30000 else 'integer']); off=C([0,1,-g//2] if typ!='bigint' else [0,-g//2,10**15,-9223372036854775807,9223372036854775807-g])
    k=f"(hash(i)%{g})::bigint+{off}" if R.random()<.8 else f"(i//{C([2,50])}+hash(i)%{C([1,1000])})%{g}+{off}"
    k=f"date '1970-01-01'+(({k})%20000)::int" if typ=='date' else f'({k})::{typ}'
    if R.random()<.3: k=f'case when i%{C([97,1009])}=0 then null else {k} end'
    if typ=='bigint' and R.random()<.3 and off==0: k=f'case when i%{C([997,50021])}=0 then i*1000000007 else {k} end'
    big=C([1000,1000,10**6,4*10**18])
    nul=C(['false','false','i%3=0',f'i>{n//2}','hash(i)%50<>0'])
    c.execute(f"create or replace table t as select {k} k,case when {nul} then null else ((hash(i+1)%{big})::bigint-{C([0,big//2])}) end v,(hash(i+2)%64)::double/8 w,((hash(i+3)%9999)::int/100.0)::decimal(12,2) m,(hash(i+4)%9)::int n from range({n}) r(i)")
    p=C([1,3])
    for j in range(p): c.execute(f"copy (select * from t where rowid%{p}={j}) to '{d}/f{j}.parquet' (row_group_size {C([20480,122880])}, compression snappy)")
def gen(d):
    src=C([f"read_parquet('{d}/*.parquet')"]*5+[f"(select * from read_parquet('{d}/*.parquet') where n<>3)",f"(select a.* from read_parquet('{d}/*.parquet') a join (values (1),(2),(5),(5)) z(x) on a.n=z.x)",f"(select k,max(v) v,max(w) w,max(m) m,n from read_parquet('{d}/*.parquet') group by k,n)"])
    aggs=R.sample(['count(*)','count(v)','sum(v)','sum(w)','min(v)','max(v)','sum(m)','avg(m)','avg(w)','min(w)','max(m)','count(*) filter (where n>4)','sum(n)','max(v) filter (where n=1)','sum(m) filter (where n=2)','count(distinct n)'],C([1,1,2,3,5]))
    q=f"select k,{','.join(f'{a} a{i}' for i,a in enumerate(aggs))} from {src} q group by k"
    if R.random()<.2: q+=C([' having count(*)>2',' having sum(n)>9'])
    m=len(aggs)
    return C([q,f"select count(*),count(k),{','.join(f'sum(a{i}::double),min(a{i}),max(a{i}),count(a{i})' for i in range(m))} from ({q}) z",f'{q} order by a0 desc nulls last,k nulls last limit 50'])
def norm(v):
    if v is None or v in ('NULL',''): return 'NULL'
    try: return str(int(v)) if str(v).lstrip('-').isdigit() else '%.12g'%float(v)
    except (ValueError,TypeError): return str(v)
def close(a,b):
    if a==b: return True
    try: return abs(float(a)-float(b))<=1e-9*max(abs(float(a)),abs(float(b)))
    except ValueError: return False
ok=bad=shared=refused=0
for i in range(N):
    with tempfile.TemporaryDirectory() as d:
        make(d)
        for _ in range(4):
            q=gen(d); args=[B,'--no-init','--workers',C(['2','4','8'])]+C([[],[],[],['--memory',C(['1','60'])]])
            try: want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
            except duckdb.Error: refused+=1; continue
            r=subprocess.run(args+[q],capture_output=True,text=True)
            got=sorted([norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
            if r.returncode or len(got)!=len(want) or not all(len(a)==len(b) and all(map(close,a,b)) for a,b in zip(got,want)): bad+=1; print('BAD',args,q,r.stderr[:300],[x for x in zip(got,want) if x[0]!=x[1]][:3],len(got),len(want),flush=True)
            else: ok+=1
            shared+='add shared groups' in subprocess.run(args+['explain analyze '+q],capture_output=True,text=True).stdout
print(seed,'ok',ok,'bad',bad,'refused',refused,'shared',shared)
