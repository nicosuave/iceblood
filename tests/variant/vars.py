# variants in SQL compared with DuckDB as text: vars.py BIN [SEED] [v]
import sys,tempfile,subprocess,csv,io,duckdb,random,json,concurrent.futures as cf
c=duckdb.connect(); c.sql("set timezone='UTC'"); R=random.Random(int(sys.argv[2]) if len(sys.argv)>2 else 1)
S=['a','b','x','abc','',' ','null','NULL','a b','c,d','it\'s','"q"','\\','[1]','{','k: v','true','7','1.5','2020-01-01','é','日本','tab\t','new\nline','a=b','(x)']
K=['a','b','k','','x y','é','it\'s','l','key','value']
def j(d=0):
    r=R.random()
    if d<3 and r<.2: return [j(d+1) for _ in range(R.randint(0,4))]
    if d<3 and r<.45: return {k:j(d+1) for k in R.sample(K,R.randint(0,4))}
    return R.choice([None,True,False,R.randint(-9,9),R.randint(-9,9),R.randint(-10**12,10**12),R.randint(0,300),2.5,-0.5,1.0,7.0,round(R.uniform(-1e3,1e3),3),1e300,1e-9,R.choice(S),R.choice(S),R.choice(S)])
def q(s): return s.replace("'","''")
def e():
    if R.random()<.55: return "'"+q(json.dumps(j(),ensure_ascii=R.random()<.3))+"'::json::variant"
    return R.choice(["1::bigint","1.0::double","1.50::decimal(9,2)","1.500::decimal(18,3)","-7::bigint","123456789012345678901.5::decimal(38,1)","0.1::decimal(9,1)","true","false","'a'","'it''s'","date '2020-01-01'","date '1960-02-29'","timestamp '2020-01-01 00:00:00'","timestamp '2020-01-01 10:20:30.5'","timestamptz '2020-01-01 10:20:30+00'","timestamp_ns '2020-01-01 10:20:30.123456789'","time '10:20:30'","'\\xAA\\x00b'::blob","'52633e0e-977f-4ae9-9c0b-2d6234db1f82'::uuid","[1::bigint,2::bigint]","['a','b c',null]","{'a':1::bigint,'b':'x'}","{'a':[1.5::double]}","map{'a':1::bigint}","'nan'::double","-0.0::double","0::bigint"])+"::variant"
H=[e() for _ in range(70)]
V="(values "+','.join(f"({i},{x})" for i,x in enumerate(H))+",(99,null)) t(id,v)"
O="(values "+','.join(f"({i},'{q(json.dumps({'a':R.choice([1,2,3,None,2.5]),'b':R.choice(['x','y','z',None,'10']),'l':[R.randint(0,3) for _ in range(R.randint(0,3))],'n':{'k':R.randint(0,5)}}))}'::json::variant)" for i in range(30))+") t(id,v)"
Q=[l for l in '''select id,v from @V
select id,v::varchar from @V
select id,variant_extract_string(v,'') from @V
select id,to_json(v)::varchar from @V
select id,v::json::varchar from @V
select id,v.a,v['b'],v[1],v[2],v.k.a from @V
select id,v.a is null,v[1] is null from @V
select id,variant_keys(v),variant_array_length(v),variant_exists(v,'a'),variant_exists(v,'') from @V where v is not null
select id,variant_keys(v,'k'),variant_array_length(v,'l'),variant_extract_string(v,'a') from @V
select id,variant_type(v) from @V where not variant_type(v) in ('INT64','UINT64')
select id,variant_typeof(v) from @V where not variant_type(v) in ('INT64','UINT64','DECIMAL')
select id from @V order by v,id
select id from @V order by v desc,id
select v,count(*) from @V group by v having count(*)=1 order by v
select count(*) from @V group by v order by 1
select count(distinct v),count(v) from @V
select min(v)::varchar,max(v)::varchar from @V where id<60 and id>58
select a.id,b.id from @Va join @Wb on a.v=b.v
select a.id,b.id from @Va,@Wb where a.v<b.v and a.id<20 and b.id<20
select id from @V where v=1
select id from @V where v='a'
select id from @V where v in (1,'a',true)
select id from @V where v<>1
select id from @V where v>1
select id from @V where v between 0 and 5
select id,row_number() over (partition by v order by id) from @V
select id,rank() over (order by v) from @V
select id,[v,v],{'q':v} from @V
select id,variant_contains(v,'a'::variant),variant_contains(v,1::bigint::variant),variant_contains(v,'{"a":1}'::json::variant) from @V
select id,v::varchar || '!' from @V
select id,coalesce(v,'none'::variant),case when id>5 then v end,nullif(v,1::bigint) from @V
select id,v.a::bigint,v.b::varchar,v.a::double,v.n.k::int from @O
select id,v.l::bigint[],v.l[1]::bigint,v.l::variant[] from @O
select v.a,count(*) from @O group by v.a order by 1
select v.b::varchar b,sum(v.a::double),avg(v.n.k),min(v.a)::varchar,max(v.b)::varchar,sum(v.n.k) from @O group by 1 order by 1
select id from @O where v.a>1 and v.b='x'
select id from @O where v.a::int=2 order by v.n.k desc,id
select id,x from (select id,unnest(v.l::variant[]) x from @O) order by id,x
select id,upper(v.b),length(v.b::varchar),v.b||'-'||v.a,v.b like '_' from @O
select id,v.n.k+1,v.n.k*2,-v.n.k,v.n.k/2,v.n.k+v.n.k,v.n.k+0.5::double from @O
select id,abs(v.n.k),floor(v.n.k),sqrt(v.n.k) from @O
select id,case when v.n.k=1 then 'one' when v.n.k>1 then 'more' else 'less' end from @O
select id from @O where v.a in (select b.v.a from @Ob where b.id<4)
select id from @O where v.a not in (select b.v.a from @Ob where b.id<4 and b.v.a is not null)
select v from @V union select v from @V order by v limit 0
select count(*) from (select v from @V union select v from @W)
select count(*) from (select v from @V intersect select v from @W where id<20)
select count(*) from (select v from @V except select v from @W where id<20)
select distinct v.b from @O order by 1
select list(v order by v,id)[1:3]::varchar,arg_min(id,v),string_agg(v.a,'|' order by id) from @O
select list(distinct v.a order by v.a)::varchar,count(*) from @O
select id,lag(v.a) over (order by id) from @O
select id,{'a':id,'b':[v.a::varchar]}::variant from @O
select [1::bigint,2::bigint]::variant::bigint[],['a',null]::variant::varchar[],[[1::bigint]]::variant::bigint[][],{'a':1::bigint}::variant,map{'k':[1.5::double]}::variant
select list_contains([1::variant,'a'::variant],'a'::variant),list_contains([1::variant],2::variant)
select '2020-01-01'::variant::date,date '2020-01-01'::variant::timestamp,timestamp '1969-12-31 23:00:00'::variant::date,timestamp '1969-12-31 23:00:00'::variant::time
select 2.5::variant::int,true::variant::int,'12'::variant::int,1.255::variant::decimal(5,2),0.1::variant::double,3::variant::bool,0.0::variant::bool'''.split('\n')]
def ours(s):
    p=subprocess.run([sys.argv[1],'--warehouse',tempfile.gettempdir(),s],capture_output=True,text=True,timeout=60)
    if p.returncode: return 'ERR '+(p.stderr or p.stdout).strip()[:150]
    return [tuple(r) for r in csv.reader(io.StringIO(p.stdout,newline=''))][1:]
W="(values "+','.join(f"({i},{x})" for i,x in enumerate(R.sample(H,35)))+",(99,null)) t(id,v)"
def fill(s):
    for a in 'VWO':
        t={'V':V,'W':W,'O':O}[a]
        for al in 'ab': s=s.replace(f'@{a}{al}',t.replace(') t(id,v)',f') {al}(id,v)'))
        s=s.replace('@'+a,t)
    return s
jobs=[]
for s in Q:
    f=fill(s)
    try:
        rel=c.sql(f); n=len(rel.columns); cols=','.join(f'c{i}' for i in range(n))
        w=[tuple('NULL' if x is None else str(x) for x in r) for r in c.sql("select "+','.join(f'c{i}::varchar' for i in range(n))+f" from ({f}) z({cols})").fetchall()]
    except Exception as x: w='ERR '+str(x)[:150].replace('\n',' ')
    jobs.append((s,f,w))
bad=0
with cf.ThreadPoolExecutor(4) as ex:
    for (s,f,w),g in zip(jobs,ex.map(lambda t:ours(t[1]),jobs)):
        if isinstance(w,str) and isinstance(g,str): print('both fail:',s,'|',w[:90],'|',g[:90]); continue
        if isinstance(w,str) or isinstance(g,str): bad+=1; print('DIFF',s,'\n   duckdb',str(w)[:200],'\n   ours  ',str(g)[:200]); continue
        if 'order by' not in s or 'over' in s: w,g=sorted(w),sorted(g)
        if w!=g:
            bad+=1; print('DIFF',s,len(w),len(g)); k=0
            for x,y in zip(w,g):
                if x!=y: print('   duckdb',x,'\n   ours  ',y); k+=1
                if k>=3: break
print(len(jobs),'queries,',bad,'different')
