# Differential test of HAVING over files whose row groups share few keys, so that workers drop groups before the merge
# (exec/complete.blood), against DuckDB. BIN SEED N. Files are sorted, in blocks out of order, overlapping, listed twice, or without order,
# keys may be null, lie at the ends of their type, or go on in the next row group or file.
import sys,random,subprocess,duckdb,csv,io,os,tempfile
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
c.execute('set threads=1; set preserve_insertion_order=true')
def make(d):
    n=C([5000,20000,60000]); per=C([1,2,4,7,300,5000]); typ=C(['integer','bigint','date','smallint'])
    if typ=='smallint': per=max(per,4)
    k={'date':f"date '1970-01-01' + (i//{per})::int",'bigint':f'(i//{per}+{C([0,0,-9223372036854775808,9223372036854775807-n//per,-3000])})::bigint'}.get(typ,f'(i//{per}-{C([0,100])})::{typ}')
    if R.random()<.15: k=f'case when i%{C([97,1009])}=0 then null else {k} end'
    c.execute(f"create or replace table t as select i, {k} k, ((i*7919)%101)::int v, ((i*31)%17)::double/4 w, case when i%5=0 then null else i%{C([3,50])} end n from range({n}) r(i)")
    how=C(['sorted']*4+['blocks','blocks','descending','near','mixed'])
    order={'sorted':'i','blocks':f'hash(i//{C([2048,4096])}), i','descending':'i desc','near':'i+hash(i)%50','mixed':'hash(i)'}[how]
    c.execute(f'create or replace table u as select *, row_number() over (order by {order}) r from t')
    parts=C([1,1,2,5]); lap=C([0,0,0,1,900])
    for p in range(parts):
        c.execute(f"copy (select k,v,w,n from u where r>{p*n//parts} and r<={(p+1)*n//parts+lap} order by r) to '{d}/f{R.randrange(100)}_{p}.parquet' (row_group_size {C([2048,2048,4096,20000])}, compression {C(['zstd','snappy'])})")
    return how
def gen(d):
    src=C([f"read_parquet('{d}/*.parquet')"]*6+[f"(select * from read_parquet('{d}/*.parquet') where v%{C([2,3])}<>1)",f"(select * from read_parquet('{d}/*.parquet') where k>(select min(k) from read_parquet('{d}/*.parquet')))",f"(from read_parquet('{d}/*.parquet') union all from read_parquet('{d}/*.parquet'))",f"(select a.* from read_parquet('{d}/*.parquet') a join (values (1),(2),(50)) z(v) on a.v=z.v)"])
    aggs=R.sample(['count(*)','sum(v)','sum(w)','min(v)','max(v)','count(n)','sum(n)','avg(v)','min(k)','max(w)','count(distinct v)'],C([1,2,3]))
    having=C(['sum(v)>{}','sum(v)<{}','count(*)>{}','count(*)={}','count(n)<{}','max(v)>{}','min(v)>{}','sum(w)>{}','sum(n)>{}','avg(v)>{}','count(*)>{} and sum(v)<400','sum(v)>{} or count(n)=0']).format(C([0,1,2,3,5,40,90,99,150,300,10000]))
    if R.random()<.2: having+=' and k is not null'
    key=C(['k']*8+['k,n','n,k'])
    return f"select {key}, {', '.join(aggs)} from {src} q group by {key} having {having}"
def norm(v):
    if v is None or v=='NULL' or v=='': return 'NULL'
    try: return '%.9g'%float(v) if not str(v).lstrip('-').isdigit() else str(int(v))
    except (ValueError,TypeError): return str(v)
ok=bad=rows=0
for i in range(N):
    with tempfile.TemporaryDirectory() as d:
        how=make(d)
        for _ in range(4):
            q=gen(d); want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall()); rows+=len(want)>0
            r=subprocess.run([B,'--no-init','--workers',C(['1','2','4'])]+C([[],['--cache-memory','0']])+[q],capture_output=True,text=True)
            got=sorted([norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
            if r.returncode or got!=want: bad+=1; print('BAD',how,q,r.stderr[-400:],got[:3],want[:3],len(got),len(want),flush=True)
            else: ok+=1
print(seed,'ok',ok,'bad',bad,'with rows',rows)
sys.exit(bool(bad))
