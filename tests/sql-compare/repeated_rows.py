# repeated_rows.py BIN SEED N [ROWS]: distinct and other aggregates over rows that repeat in runs, of dictionaries, plain pages and NULLs, in files that lack columns, with filters, joins, row-counting aggregates beside, against DuckDB.
from place import TESTS
import sys,os,shutil,random,subprocess,csv,io,math,duckdb,numpy as np,pyarrow as pa,pyarrow.parquet as pq
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]);ROWS=int(sys.argv[4]) if len(sys.argv)>4 else 60000
R=random.Random(seed);G=np.random.default_rng(seed);C=R.choice;D=f'{TESTS}/repeated/{seed}_{os.getpid()}';os.makedirs(D,exist_ok=True);c=duckdb.connect()
def runs(n,card,mean):
    if mean<=1:return G.integers(0,card,n)
    k=G.integers(0,card,n);return np.repeat(k,G.geometric(1/mean,n))[:n]
def table(i):
    mean=C([1,3,40,900,5000]);n0=max(1,int(ROWS*R.random())+1)
    base=runs(n0,10**6,mean) # one run structure shared by columns, or each its own
    shared=R.random()<.6
    def col(card,f=lambda x:x):
        x=(base%card) if shared else runs(n0,card,C([1,mean,7]));return f(x)
    def nul(a,typ):
        q=C([0,0,.02,.5,1]) ;m=(G.random(n0)<q) if R.random()<.5 else (runs(n0,100,50)<q*100)
        return pa.array(a,type=typ,mask=np.asarray(m))
    t={'a':nul(col(C([1,5,300])),pa.int32()),'b':nul(col(C([10,5000,10**6]))*1000003-9*10**9,pa.int64()),'s':pa.array(['t%d'%x if x%7 else '' for x in col(C([3,200,4000]))]),
       'z':pa.array([None if x%5==0 else 'long text number %d'%x for x in col(C([10,3000]))],pa.string()),'x':nul(col(50)/8.0-1,pa.float64()),'f':nul(col(2)==1,pa.bool_()),
       'd':nul(col(400),pa.int32()).cast(pa.date32()),'h':nul(col(30).astype(object),pa.decimal128(38,2)),'i':pa.array(np.arange(n0),pa.int64())}
    if i and R.random()<.3:t.pop(C(['b','s','z','a']))
    t=pa.table(t)
    dic=C([True,True,True,False,['a','s','b'],['b','z']])
    pq.write_table(t,f'{D}/t{i}.parquet',use_dictionary=dic,row_group_size=C([1000,20000,10**6]),data_page_size=C([500,20000,2**20]),compression=C(['none','snappy','zstd']),data_page_version=C(['1.0','2.0']),dictionary_pagesize_limit=C([3000,2**20]))
K=['a','a','s','s','z','f','d','b','a%3','lower(s)','x','h','length(z)','b%10']
V=['b','b','a','s','z','x','d','h','b%1000','s||a','i//500','coalesce(b,a)','f','upper(z)']
O=['min(b)','max(s)','min(z)','max(x)','any_value(1)','max(d)','bit_or(a)','bit_and(a)','bool_or(f)','min(a+1)','max(h)']
P=['count(*)','count(b)','sum(a)','count(z)','sum(b)','count(*) filter (where a>1)','avg(a)','max(i)','sum(distinct a)','arg_max(b,i)']
W=['','','',"s<>''",'a>1','a is not null',"z like '%1%'",'b>0','i%7<3','i%5000<100','a in (1,2,3) and s<>\'\'','x>0 or f','a=2',"s>'t3'",'b is null','i>100000000']
J=['','','','join (select distinct a ka from t where a%2=0) q on a=ka','left join (select a ka,count(*) kc from t group by 1) q on a=ka','semi join (select a ka from t where f) q on a=ka','join (select unnest([1,1,2]) ka) q on a=ka']
def gen():
    ks=R.sample(K,C([0,1,1,1,2,2,3]));ag=[]
    for _ in range(C([0,1,1,1,2]) if ks else C([1,1,2])):ag.append(f'count(distinct {C(V)})'+(f' filter (where {C(["a>1","f"])})' if R.random()<.15 else ''))
    ag+=R.sample(O,C([0,0,0,1,2]));ag+=R.sample(P,C([0,0,0,0,1]))
    if not ks and not ag:ag=['count(distinct b)']
    w=C(W);src='t'
    if R.random()<.1:src='(select * from t union all select * from t where a>1)'
    q=f"select {', '.join(ks+ag)} from {src} t {C(J)}"+(f' where {w}' if w else '')
    if ks:q+=' group by '+', '.join(map(str,range(1,len(ks)+1)))
    if not ag and R.random()<.5:q=f"select distinct {', '.join(ks)} from t"+(f' where {w}' if w else '')
    tot=len(ks)+len(ag)
    if ks and R.random()<.25:q+=' order by '+', '.join(f'{j} desc nulls last' for j in [tot]+list(range(1,tot)))+f' limit {C([1,10])}'
    return q
def norm(v):
    if v is None or v=='NULL':return 'NULL'
    if isinstance(v,bool):return str(v).lower()
    try:return round(float(v),6)+0.0
    except (ValueError,TypeError):return str(v)
ok=bad=err=0
for n in range(N):
    if n%8==0:
        for f in os.listdir(D):os.remove(f'{D}/{f}')
        nf=C([1,1,2,5])
        for i in range(nf):table(i)
    q=gen();w=f"with t as (select * from read_parquet('{D}/t*.parquet', union_by_name=true)) "+q
    try:want=[[norm(v) for v in x] for x in c.execute(w).fetchall()]
    except duckdb.Error as e:err+=1;print(str(e)[:150]) if err<3 else 0;continue
    o=['--workers',C(['1','2','4','9'])]+C([[],['--cache-memory','0']])+C([[],[],['--memory',C(['2','16'])]])
    r=subprocess.run([B,'--no-init','--mode','csv',*o,w],capture_output=True,text=True)
    got=[[norm(v) for v in (x or [''])] for x in csv.reader(io.StringIO(r.stdout))][1:]
    k=lambda x:[(isinstance(v,str),v) for v in x]
    if r.returncode or sorted(got,key=k)!=sorted(want,key=k):
        bad+=1;a,b=sorted(got,key=k),sorted(want,key=k);print('BAD',n,o,q,r.stderr[:260],[(x,y) for x,y in zip(a,b) if x!=y][:2],len(a),len(b),flush=True)
    else:ok+=1
print(seed,'ok',ok,'bad',bad,'refused',err)
shutil.rmtree(D)
sys.exit(bool(bad))
