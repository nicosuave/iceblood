"""rand.py BIN SEED SESSIONS: sessions of 25 random groupings over snapshots of ev2 and evd, few shapes so that they repeat, against DuckDB."""
import duckdb,json,os,random,re,subprocess,sys
B=sys.argv[1]; R=random.Random(int(sys.argv[2])); D=os.environ['ICEBLOOD_TESTS']+'/buckets/wh/ev/data'; con=duckdb.connect(); con.execute("set timezone='UTC'")
con.execute(f"create table e as select id,ts,event,user_id,amount,price,0 v from read_parquet('{D}/b*.parquet') where id%50=0 or amount<50")
for c in range(20): con.execute(f"insert into e select *,{c+1} from read_parquet('{D}/l{c}.parquet') where id%50=0 or amount<50"); con.execute(f"create or replace table d{c} as select id from read_parquet('{D}/e{c}.parquet')")
con.execute("create table d as "+" union all ".join(f"select id,{c+1} v from d{c}" for c in range(20)))
KEYS=["event","date_trunc('day',ts)","amount%7","substr(user_id,1,1)","case when amount%5=0 then null else event end","hour(ts)"]
AGGS=["count(*)","sum(amount)","min(ts)","max(price)","min(event)","max(user_id)","count(case when amount>4 then 1 end)","sum(amount::decimal(12,2))","min(case when amount%3=0 then amount end)","sum(case when id%2=0 then id end)"]
bad=n=hits=0
for _ in range(int(sys.argv[3])):
    shapes=[(R.sample(KEYS,R.randrange(3)),R.sample(AGGS,R.randrange(1,5)),R.choice(['','','event like \'c%\'','amount%3=1','event=\'cart_viewed\''])) for _ in range(4)]
    qs,ds=[],[]
    v=R.randrange(5)
    for _ in range(25):
        k,a,w=R.choice(shapes); t=R.choice(['ev2','evd','evd']); v=min(20,v+R.randrange(3)) if R.random()<.9 else R.randrange(21)
        c=["(id%50=0 or amount<50)"]+([w] if w else [])
        if R.random()<.5: c.append(f"ts>=timestamp '2026-01-0{R.randrange(1,9)} 00:00:00'+interval ({R.choice([0,0,777])}) minute")
        if R.random()<.2: c.append(f"ts<timestamp '2026-01-15 0{R.randrange(6)}:00:00'")
        s="select "+','.join(f'{x} k{i}' for i,x in enumerate(k))+(',' if k else '')+','.join(f'{x} a{i}' for i,x in enumerate(a))+" from {} where "+' and '.join(c)+(' group by '+','.join(str(i+1) for i in range(len(k))) if k else '')
        o=f" order by all"
        dv=f"(select * from e where v<={v}"+(f" and not exists(from d where d.id=e.id and d.v<={v} and d.v>e.v)" if t=='evd' else '')+")"
        qs.append(f"select md5(string_agg(x,'|' order by x)) h,count(*) n from (select to_json(q)::varchar x from ({s.format(f'{t} at (version => {1000+v})')}) q)"); ds.append(f"select md5(string_agg(x,'|' order by x)) h,count(*) n from (select to_json(q)::varchar x from ({s.format(dv)}) q)")
    r=subprocess.run([B,'--folder','s3://wh','--workers','4','--no-init','--stats',';'.join(qs)],capture_output=True,text=True); out=r.stdout+r.stderr
    hits+=sum(int(x) for x in re.findall(r'(\d+) files of \d+ have',out))
    got=re.findall(r'^([0-9a-f]{32}),(\d+)$',r.stdout,re.M)
    if len(got)!=25: print('ran',len(got),out[-600:]); bad+=1; continue
    for q,s,g in zip(qs,ds,got):
        w=con.execute(s).fetchone(); n+=1
        if (w[0],str(w[1]))!=g: bad+=1; print('BAD',g,w,q[:700]) if bad<4 else 0
print(sys.argv[2],n,'queries',bad,'bad',hits,'files from entries')
