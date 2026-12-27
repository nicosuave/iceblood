# dictionaries.py BIN SEED N: filters on integers, unsigned ones, dates, times and decimals in dictionaries, some in long runs, some that lack every value asked for,
# in few or many row groups of 1 to 12 files, against DuckDB.
import duckdb,random,subprocess,sys,tempfile,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]);R=random.Random(seed);C=R.choice;T=tempfile.mkdtemp(prefix='iceblood-cut-');d=duckdb.connect();bad=rows=0
def lits(t,k):
    b={'utinyint':200,'usmallint':60000,'uinteger':4294967290,'ubigint':18446744073709551610,'tinyint':-120,'smallint':-32760,'integer':-2147483640,'bigint':-9223372036854775800}
    if t in b: v=b[t]+k%6 if R.random()<.5 else k%100; return f"{v}::{t}"
    if t=='date': return f"(date '2020-01-01'+{k})::date"
    if t.startswith('timestamp'): return f"(timestamp '2020-01-01'+interval ({k}) hour)::{t}"
    if t=='decimal(9,2)': return f"({k}/4)::decimal(9,2)"
    if t=='decimal(18,3)': return f"({k}*1000000/4)::decimal(18,3)"
    if t=='time': return f"(time '00:00:00'+interval ({k%1000}) minute)::time"
types=['utinyint','usmallint','uinteger','ubigint','tinyint','smallint','integer','bigint','date','timestamp','timestamp_ns','timestamptz','decimal(9,2)','decimal(18,3)','time']
S=0
for r in range(max(1,N//20)):
    ts=R.sample(types,4); pool=[[lits(t,R.randrange(2000)) for _ in range(C([2,5,60]))] for t in ts]
    files=C([1,1,3,12]);S=S+1
    for f in range(files):
        n=C([100000,200000,300000]); run=C([1,7,3000,50000])
        cols=', '.join(f"case when hash(i,{j}+{f})%11={C([0,99])} then null else ([{','.join(R.sample(p,C([len(p),max(1,len(p)//2)])))}])[1+(((i//{C([1,run,run])})*{C([1,1,7919])})%{C([len(p),len(p),2])})%{max(1,len(p)//2)}] end c{j}" for j,p in enumerate(pool))
        d.execute(f"copy (select i v,{cols} from range({n}) r(i)) to '{T}/{S}_{f}.parquet' (row_group_size {C([n,n,100000,20000])}, compression {C(['snappy','zstd','uncompressed'])})")
    for _ in range(20):
        def cond():
            j=R.randrange(4);p=pool[j]+[lits(ts[j],R.randrange(2000)) for _ in range(3)]
            return C([f"c{j}={C(p)}",f"c{j} between {C(p)} and {C(p)}",f"c{j}<{C(p)}",f"c{j}>={C(p)}",f"c{j} in ({C(p)},{C(p)},{C(p)})",f"c{j}<>{C(p)}",f"c{j} is not null",f"not c{j}>{C(p)}",f"c{j}>{C(p)} and c{j}<{C(p)}"])
        w=C([' and ',' and ',' or ']).join(cond() for _ in range(C([1,2,2,3])))
        q=C([f"select count(*),sum(v),min(v),max(v) from '{T}/{S}_*.parquet' where {w}",f"select c{R.randrange(4)}::varchar g,count(*),sum(v) from '{T}/{S}_*.parquet' where {w} group by 1",f"select v,c0::varchar from '{T}/{S}_*.parquet' where {w} order by all limit 30",f"select count(distinct c1),count(distinct c2),count(distinct v//1000) from '{T}/{S}_*.parquet' where {w}"])
        p=subprocess.run([B,'--no-init','--mode','tabs','--workers',C(['1','2','4']),q],capture_output=True,text=True)
        a=sorted(p.stdout.split('\n')[1:-1]) if not p.returncode else p.stderr[:300]
        d.execute("set timezone='UTC'"); b=sorted('\t'.join('NULL' if v is None else str(v) for v in x) for x in d.execute(q).fetchall())
        rows+=len(b)>0 and not b[0].startswith('0\t')
        if a!=b: bad+=1; print('BAD',q.replace(T,'T'),'\n ',a[:4] if isinstance(a,list) else a,'\n ',b[:4])
    for f in range(files): os.remove(f'{T}/{S}_{f}.parquet')
os.rmdir(T); print(f'{seed}: {N} queries, {rows} with rows, {bad} bad')
