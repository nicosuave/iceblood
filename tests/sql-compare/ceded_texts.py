# count(DISTINCT text) without groups, for which workers take the scan's string tables over, against DuckDB: dictionary and plain pages, row groups of many sizes, texts of more than
# 16 MB in one row group, NULLs, deleted rows, memory limits. BIN SEED N
from place import TESTS
import sys,os,random,subprocess,tempfile,duckdb
import pyarrow as pa, pyarrow.parquet as pq
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
bad=0
with tempfile.TemporaryDirectory(dir=TESTS) as D:
    def write(name,n,kinds,long,rows,limit,page):
        t=c.sql(f"""select i::bigint id, case when hash(i,1)%{C([2,9,1000])}=0 then null when hash(i,2)%{C([2,50])}=0 then '' else repeat(chr(97+(hash(i,3)%{kinds}%26)::int),({long}+hash(i,3)%{kinds}%30)::int)||(hash(i,3)%{kinds}) end s
            from range({n}) t(i)""").to_arrow_table()
        t=t.cast(pa.schema([('id',pa.int64()),('s',pa.string())]))
        pq.write_table(t,f'{D}/{name}.parquet',row_group_size=rows,use_dictionary=limit>0,dictionary_pagesize_limit=max(limit,1),data_page_size=page,compression=C(['zstd','snappy','none']))
    names=[]
    for i in range(8):
        n=C([300,20_000,150_000,400_000]); names.append(f'f{i}')
        write(names[-1],n,C([3,2000,90_000,10_000_000]),C([0,0,20]),C([1000,20_000,150_000,1_000_000]),C([0,20_000,1<<20]),C([8_000,1<<20]))
    write('long',60_000,C([9000,10_000_000]),700,1_000_000,0,1<<20); names.append('long')
    run=lambda *a: subprocess.run([B,'--no-init','--folder',f'{D}/tables',*a],capture_output=True,text=True)
    os.mkdir(f'{D}/tables')
    # Rows deleted after they were written leave batches with holes.
    r=run(f"create table t as select * from read_parquet('{D}/f1.parquet'); insert into t select * from read_parquet('{D}/f2.parquet'); delete from t where id%{C([2,7,500])}=1")
    if r.returncode: sys.exit(f'no table: {r.stderr}')
    for i in range(N):
        some=R.sample(names,R.randint(1,len(names))); files='['+', '.join(f"'{D}/{x}.parquet'" for x in some)+']'
        src=C([f'read_parquet({files})']*4+[f"(select s from read_parquet({files}) union all select s from read_parquet('{D}/{C(names)}.parquet')) q"])
        q=f"select {C(['count(distinct s)','count(distinct s)','count(distinct s), count(distinct s) + 1','count(distinct s), count(*)'])} from {src}{C(['','','',' where s is not null',chr(32)+'where id < 1000' if 'union' not in src else ''])}"
        opt=['--workers',C(['1','3','8'])]+C([[],[],['--memory',C(['8','40','200'])]])+C([[],['--cache-memory','0']])
        want=','.join(map(str,c.execute(q).fetchone())); r=run(*opt,'--mode','csv',q); got=(r.stdout.splitlines()+['',''])[1]
        if r.returncode or got!=want: bad+=1; print('BAD',opt,q,got,want,r.stderr[-400:],flush=True)
    for w in ['1','3','8']:
        r=run('--workers',w,'--mode','csv','select count(distinct s) from t'); m=run('--workers',w,'--mode','csv','select count(*) from (select s from t where s is not null group by s) q')
        if r.returncode or m.returncode or r.stdout.splitlines()[1]!=m.stdout.splitlines()[1]: bad+=1; print('BAD after DELETE',w,r.stdout,m.stdout,r.stderr[-400:],m.stderr[-400:])
print(seed,'bad',bad,'of',N+3)
sys.exit(bool(bad))
