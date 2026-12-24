# ORDER BY with limits of 65,000 to 700,000 rows over 1.2 million, against DuckDB. BIN SEED N.
# Rows level with the last one may differ, so sums of the sort keys are compared, and of all columns if the keys are unique.
import sys,random,subprocess,tempfile,csv,io,duckdb
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); con=duckdb.connect()
def norm(v):
    try: return f'{float(v):.9g}'
    except (TypeError,ValueError): return '' if v in (None,'NULL') else str(v)
TOTAL={'id':'sum(id), sum(id*7%1009)','n':'sum(n), count(n), max(n), min(n)','r':'sum(r), count(r), max(r), min(r)','day':"count(day), max(day), min(day), sum(day-date '2020-01-01')",
    'p':'sum(p), count(p), max(p), min(p)','s':'count(s), max(s), min(s), sum(length(s))'}
bad=ok=0
with tempfile.TemporaryDirectory() as d:
    con.execute(f"""copy (select i id, case when hash(i,1)%11>0 then (hash(i,2)%{R.choice([7,5000,10**9])})::bigint-3 end n, case when hash(i,3)%9>0 then (hash(i,4)%{R.choice([100,10**7])})/8-50 end r,
        date '2020-01-01'+(i//{R.choice([1000,400000])}+hash(i,5)%{R.choice([2,900])})::int as day, (hash(i,6)%100000)::decimal(12,2)/4 p, case when hash(i,7)%5>0 then 'v'||(hash(i,8)%{R.choice([3,800000])}) end s
        from range(1200000) r(i)) to '{d}/r.parquet' (format parquet, row_group_size 60000)""")
    con.execute(f"copy (select i::bigint k, i%5 g from range(1000) r(i)) to '{d}/k.parquet' (format parquet)")
    src=f"'{d}/r.parquet'"
    for _ in range(N):
        keys=R.sample(['n','r','day','p','id'],R.randrange(1,3))
        if R.random()<.2: keys.append('s')
        if R.random()<.4 and 'id' not in keys: keys.append('id')
        order=', '.join(k+R.choice(['',' desc'])+R.choice(['',' nulls first',' nulls last']) for k in keys)
        rows=R.choice([src]*3+[f"(select r.* from {src} r join '{d}/k.parquet' k on r.id%1000=k.k where k.g<4)",f"(select * from {src} where id%2=0 union all select * from {src} where id%2=1)"])
        where=R.choice(['','','where n>0 ','where id%3>0 ','where s is not null '])
        limit=f"limit {R.choice([65000,65536,70000,100000,250000,700000])}"+R.choice(['','',' offset 1000',' offset 300000'])
        some=list(TOTAL) if 'id' in keys else keys
        q=f"select count(*), {', '.join(TOTAL[k] for k in some)} from (select * from {rows} t {where}order by {order} {limit}) z"
        want=[norm(x) for x in con.execute(q).fetchone()]
        p=subprocess.run([B,'--workers',R.choice(['1','3','4','8']),q],capture_output=True,text=True)
        got=[norm(x) for x in (list(csv.reader(io.StringIO(p.stdout)))+[[]]*2)[1]]
        if p.returncode or got!=want: bad+=1; print('BAD',q,p.stderr[:300] if p.returncode else '',[x for x in zip(got,want) if x[0]!=x[1]][:3],flush=True)
        else: ok+=1
print(seed,'ok',ok,'bad',bad); sys.exit(bool(bad))
