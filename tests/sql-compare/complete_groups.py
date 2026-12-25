# complete_groups.py BIN SEED N [OPTIONS...]: random `GROUP BY .. HAVING ..` over Parquet files whose row groups have key ranges that touch, overlap, repeat or
# are apart, so that workers may drop groups before the merge, against DuckDB.
import csv,io,os,random,subprocess,sys,tempfile,duckdb
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); opts=sys.argv[4:]; R=random.Random(seed); C=R.choice; c=duckdb.connect(config={'threads':1})
D=tempfile.mkdtemp(prefix='complete')
def table(i):
    """Files of one table, each sorted by k or nearly, with small row groups."""
    d=f'{D}/t{i}'; os.mkdir(d); at=0
    for f in range(C([1,2,3,5,70])):
        n=C([3000,20000,70000]) if f<5 else 2500
        per=C([1,1,3,4,7,200]); k=f'{at}+i//{per}'
        k=C([k,k,k,k,f'-({k})',f'case when i%{C([997,5000])}=0 then null else {k} end',f'case when i%{C([1000,9000])}=7 then {R.randrange(5000)} else {k} end',f'({k})%{C([50,4000])}',str(at)])
        G=C([2048,6144,20480]); order=C(['','',f' order by case when i//{G}%2=0 and i%{G}>={G//4*3} then i//{G}+1 when i//{G}%2=1 and i%{G}<{G//4} then i//{G}-1 else i//{G} end,i'])
        # That is what several threads of DuckDB write: the end of a row group's keys is in the next one, before that one's own.
        c.execute(f"copy (select ({k})::{C(['bigint','bigint','integer']) if i%2 else 'bigint'} k,(hash(i*7+{f})%9)::int g,(hash(i+{f})%101)::bigint-20 v,case when i%11=3 then null else (hash(i*3)%50)::decimal(9,2) end m,(hash(i)%1000)/8.0 x,date '2020-01-01'+(i//{per*40})::int d,'s'||(i%13) s from range({n}) r(i){order}) to '{d}/{f:03}.parquet' (row_group_size {G})")
        # The next file may begin with the last key of this one, or somewhere within it.
        at+=n//per+C([1,1,1,0,-1,-1,-n//per//2,-n//per,1000])
    c.execute(f"create view t{i} as from read_parquet('{d}/*.parquet')")
    return f"read_parquet('{d}/*.parquet')"
def gen(i):
    keys=C([['k'],['k'],['k'],['k','g'],['g','k'],['d'],['k','d'],['k','s'],['k+1']])
    aggs=R.sample(['sum(v)','count(*)','sum(m)','min(v)','max(v)','avg(x)','sum(x)','count(m)','count(distinct g)','max(s)','stddev(x)','min(d)','sum(v::hugeint*1000000000000)'],C([1,2,3,4]))
    where=C(['','','',' where v>0',f' where k>{R.randrange(3000)}',' where g<>2',f" where s='s{R.randrange(13)}'"])
    have=C(['sum(v)>{}','sum(v)>{}','sum(v)<-{}','sum(v)>{}','sum(m)>{}','count(*)>{}','max(v)>{}','sum(v)>{} and count(*)>2','sum(v)=0','count(m)=0','min(v)>{}','avg(v)>{}']).format(C([10,60,79,100,200,400,3000]))
    src=C(['{t}']*5+['(select * from {t} union all select * from {t}) q','(select k,g,v,m,x,d,s from {t} where v<>3) q'])
    q=f"select {', '.join(keys+aggs)} from {src}{where} group by {', '.join(keys)} having {have}"
    n=len(keys)+len(aggs); ks=', '.join(f'c{j}' for j in range(n))
    return f"select {ks} from ({q}) z({ks}) order by {', '.join(f'c{j} nulls last' for j in range(len(keys)))}"
def norm(v):
    if v is None or v in ('NULL',''): return 'NULL'
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v)
ok=bad=refused=rows=0; T=[table(i) for i in range(6)]
for _ in range(N):
    i=R.randrange(len(T)); q=gen(i)
    try: want=[[norm(v) for v in r] for r in c.execute(q.replace('{t}',f't{i}')).fetchall()]
    except duckdb.Error as e: refused+=1; print(str(e)[:200]); continue
    q=q.replace('{t}',T[i]); w=str(C([1,3,4,9]))
    r=subprocess.run([B,'--no-init','--workers',w]+opts+[q],capture_output=True,text=True)
    got=[[norm(v) for v in x] for x in csv.reader(io.StringIO(r.stdout))][1:]
    rows+=len(want)
    if r.returncode or got!=want: bad+=1; print('BAD',w,q,r.stderr[-400:],len(got),len(want),[x for x in zip(got,want) if x[0]!=x[1]][:2],flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'refused',refused,'rows',rows)
if not bad: subprocess.run(['rm','-r',D])
sys.exit(bool(bad))
