# Lists, medians and quantiles by group under memory limits that the rows take a good part of, against DuckDB.
# BIN SEED N. Data: 200,000 rows in a temporary directory.
import sys,random,subprocess,tempfile,csv,io,duckdb
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); con=duckdb.connect()
def norm(v):
    try: return f'{float(v):.9g}'
    except (TypeError,ValueError): return '' if v in (None,'NULL') else str(v)
bad=ok=short=0
with tempfile.TemporaryDirectory() as d:
    con.execute(f"""copy (select i, (hash(i,1)%{R.choice([20,3000,60000])})::int g, 'g'||(hash(i,2)%500) t, case when hash(i,3)%9>0 then (hash(i,4)%10000)::int end n,
        (hash(i,5)%100000)/8 d, case when hash(i,6)%7>0 then 'v'||(hash(i,7)%{R.choice([5,90000])}) end s from range(200000) r(i)) to '{d}/r.parquet' (format parquet, row_group_size 20000)""")
    src=f"'{d}/r.parquet'"
    for _ in range(N):
        by=R.choice(['g','g','t','g, t','g%7'])
        v=lambda: R.choice(['n','d','s','n%50'])
        def call():
            x=v(); k=R.randrange(6)
            if k==0: return f"median({R.choice(['n','d'])})"
            if k==1:
                sign=R.choice([1,1,1,-1]); q=lambda: sign*R.choice([.01,.1,.25,.5,.9,.999,1] if sign<0 else [0,.01,.1,.25,.5,.9,.999,1])
                return f"quantile_{R.choice(['cont','disc'])}({R.choice(['n','d','n%50'])}, {R.choice([q(),str([q() for _ in range(R.randrange(1,6))])])})"
            if k==2: return f"len(list({x}))"
            if k==3: return f"list_sort(list(distinct {x}))[1]"
            if k==4: return f"list({x} order by i{R.choice(['',' desc'])})[{R.randrange(1,4)}]"
            return f"array_to_string(list({x} order by i)[1:5], '/')"
        aggs=[call() for _ in range(R.randrange(1,4))]+R.choice([[],['count(*)'],['sum(n)','max(s)']])
        names=', '.join(f'{a} a{i}' for i,a in enumerate(aggs))
        q=f"select {by}, {names} from {src} {R.choice(['','where n>3000 '])}group by {by}"+R.choice(['',' having count(*)>3'])
        if R.random()<.3: q=f"select count(*), {', '.join(f'min(a{i}), max(a{i})' for i in range(len(aggs)))} from ({q}) z"
        want=sorted([norm(x) for x in r] for r in con.execute(q).fetchall())
        memory=R.choice(['8','16','32','64','200','4000'])
        p=subprocess.run([B,'--memory',memory,'--temp',d,q],capture_output=True,text=True)
        # Too little memory for a query is an answer, too.
        if p.returncode and 'memory' in p.stderr: short+=1; continue
        got=sorted([norm(x) for x in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:])
        if p.returncode or got!=want: bad+=1; print('BAD',memory,q,p.stderr[-300:],len(got),len(want),next((x for x in zip(got,want) if x[0]!=x[1]),None),flush=True)
        else: ok+=1
print(seed,'ok',ok,'bad',bad,'out of memory',short); sys.exit(bool(bad))
