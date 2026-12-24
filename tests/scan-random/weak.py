"""Filters that pass most rows, which wait for the keys of a join: random queries over a simulated store, with the columns read at
once, after the filters, and as the engine likes, compared with DuckDB. BIN [SEED [N]]"""
import os,random,shutil,subprocess,sys
from concurrent.futures import ThreadPoolExecutor
import duckdb,numpy as np,pyarrow as pa,pyarrow.parquet as pq
from place import DATA,S3SIM
BIN=os.path.abspath(sys.argv[1]); SEED=int(sys.argv[2]) if len(sys.argv)>2 else 1; N=int(sys.argv[3]) if len(sys.argv)>3 else 100
PORT=9147
rnd=random.Random(SEED); rng=np.random.default_rng(SEED)
home=DATA+'weak/'; shutil.rmtree(home,ignore_errors=True); os.makedirs(home)
def holes(xs,share,typ): return pa.array(xs,type=typ,mask=rng.random(len(xs))<share)
def cents(xs): return [int(x)/100 for x in xs]
for k in range(3):
    n=150_000
    q=rng.integers(-3,100,n); p=rng.integers(-500,100_000,n)
    t=pa.table({'k':pa.array(rng.integers(0,20_000,n)+k*15_000),'id':pa.array(np.arange(n)+k*n),
        'q':holes(q,0.05,pa.int32()),'p':holes(p,0.05,pa.int64()).cast(pa.decimal128(19,0)).cast(pa.decimal128(21,2)),
        'w':holes(rng.integers(-9,1<<60,n),0.02,pa.int64()).cast(pa.decimal128(38,0)),'r':holes(rng.normal(50,30,n),0.05,pa.float64()),
        'd':holes(rng.integers(8000,12000,n).astype('int32'),0.02,pa.int32()).cast(pa.date32()),'s':pa.array([f's{x}' for x in rng.integers(0,3000,n)]),
        'm':pa.array(rng.integers(0,1000,n))})
    # One file has no page index, and one has columns in dictionaries.
    pq.write_table(t,home+f'big{k}.parquet',compression='zstd',row_group_size=60_000,data_page_size=8_192,write_batch_size=1024,write_page_index=k!=1,use_dictionary=k==2)
for i,keys in enumerate([5,60,800]):
    ks=rng.choice(50_000,keys,replace=False)
    pq.write_table(pa.table({'k':pa.array(ks),'tag':pa.array([f't{x%7}' for x in ks])}),home+f'keys{i}.parquet')
def weak():
    f=rnd.choice(['q','p','w','r','d','s'])
    v={'q':['0','-1','3','50'],'p':['0','-100','25000.5'],'w':['0','-3','400000000000000000'],'r':['0.0','-20.5','49.5'],'d':["date '1992-01-01'","date '1994-06-01'"],'s':["'s1'","'s2'"]}[f]
    return f"b.{f} {rnd.choice(['>','>=','>','<>'])} {rnd.choice(v)}"
def query():
    both=[weak() for _ in range(rnd.randint(1,4))]
    if rnd.random()<0.3: both.append(f'b.m < {rnd.choice([3,40,900])}')
    if rnd.random()<0.2: both.append(rnd.choice(['b.q is not null','b.q % 2 = 0','b.p > b.q']))
    out=rnd.sample(['b.q','b.p','b.w','b.d','b.s','b.r','b.m'],rnd.randint(1,4))
    sums=', '.join(f'count({c}), min({c}), max({c})' for c in out)
    key=rnd.randrange(3); on='b.k = x.k'; where=' and '.join(both)
    big="'{at}big*.parquet'"; keys=f"'{{at}}keys{key}.parquet'"
    way=rnd.randrange(4)
    if way==0: return f'select count(*), {sums} from {big} b, {keys} x where {on} and {where}'
    if way==1: return f'select x.tag, count(*), {sums} from {big} b join {keys} x on {on} where {where} group by x.tag order by 1'
    if way==2: return f'select count(*), {sums} from {big} b where b.k in (select k from {keys}) and {where}'
    return f"select b.id, {', '.join(out)} from {big} b, {keys} x where {on} and {where} order by b.id limit {rnd.choice([10,5000])}"
env={**os.environ,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{PORT}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1','NO_PROXY':'127.0.0.1','no_proxy':'127.0.0.1'}
store=subprocess.Popen([S3SIM,'--port',str(PORT),DATA],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
con=duckdb.connect()
def ours(q,mode):
    p=subprocess.run([BIN,'--payload',mode,q.replace('{at}','s3://weak/')],capture_output=True,text=True,env=env,timeout=60)
    return p.stdout if p.returncode==0 else 'error: '+p.stderr
def num(x):
    try: return format(float(x),'.12g')
    except ValueError: return x
def rows(text): return [[num(x) for x in l.split(',')] for l in text.strip().split('\n')[1:]]
def theirs(q):
    r=con.sql(q.replace('{at}',home)).fetchall()
    return [['NULL' if x is None else num(str(x)) for x in l] for l in r]
bad=0
try:
    qs=[query() for _ in range(N)]
    with ThreadPoolExecutor(3) as pool:
        for q in qs:
            want=theirs(q)
            for mode,got in zip(['early','late','auto'],pool.map(lambda m: ours(q,m),['early','late','auto'])):
                if got.startswith('error') or rows(got)!=want:
                    mine=[] if got.startswith('error') else rows(got)
                    first=next(((a,b) for a,b in zip(mine,want) if a!=b),None)
                    bad+=1; print(f'{mode} differs: {q}\n  {len(mine)} rows, not {len(want)}, first apart: {first} {got[:300] if not mine else ""}')
finally: store.kill()
print(f'{N} queries, {bad} wrong'); sys.exit(bad>0)
