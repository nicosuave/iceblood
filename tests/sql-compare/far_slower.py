# Random queries over 200,000 rows and over lists of 100,000, timed beside DuckDB: prints those that take over 0.25 s and over 6 times as
# long as DuckDB (SLOW), and those we refuse. Answers aren't compared. Stops after MAX seconds (85).
# Usage: far_slower.py BIN SEED COUNT
import sys,random,duckdb,subprocess,time,re,os,tempfile,threading
B,seed,n=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); r=random.Random(seed); C=r.choice; tmp=tempfile.TemporaryDirectory(prefix='far-slower-'); D=tmp.name
if not os.path.exists(D+'/f.parquet'):
    c=duckdb.connect()
    c.execute(f"""copy (select i id, (random()*50)::int g, (random()*20000)::int m, case when random()<.1 then null else 'k'||(random()*3000)::int end s, repeat(chr(97+(i%26)::int),(random()*40)::int)||i u, random()*1000 d, (random()*100000)::decimal(12,2) p, date '2020-01-01'+(random()*900)::int dt, timestamp '2021-01-01'+to_seconds(i*7) ts, [ (random()*30)::int for x in range((i%6)::int)] xs, {{'a':(i%9)::int,'b':'s'||(i%70)}} st, map([i%5,7],['x','y'||i%11]) mp, '{{"a":'||i%40||',"b":["q",'||i||']}}' js from range(200000) t(i)) to '{D}/f.parquet'""")
    c.execute(f"copy (select i k, 'k'||i s, (i%50)::int g, random() w, date '2020-01-01'+i::int dt from range(3000) t(i)) to '{D}/k.parquet'")
    c.execute(f"copy (select 1 one, list(i%50) xs, list('t'||i%500) ss, string_agg('w'||i%900,' ') tx from range(100000) t(i)) to '{D}/l.parquet'")
F,K,L=f"'{D}/f.parquet'",f"'{D}/k.parquet'",f"'{D}/l.parquet'"
num=lambda a:C([f'{a}.id',f'{a}.g',f'{a}.m',f'{a}.st.a',f'len({a}.xs)',f'{a}.p',f'{a}.d',f'length({a}.u)',f'month({a}.dt)',f"json_extract({a}.js,'$.a')::int",f'{a}.id%1000',f'hash({a}.s)%97'])
txt=lambda a:C([f'{a}.s',f'{a}.u',f'{a}.st.b',f'left({a}.u,3)',f'upper({a}.s)',f"{a}.s||'-'||{a}.g",f"{a}.js",f"{a}.mp[7]",f"regexp_replace({a}.u,'[0-9]+','#')",f"{a}.xs::varchar",f"split_part({a}.js,'\"',4)",f"{a}.dt::varchar"])
nest=lambda a:C([f'{a}.xs',f'{a}.st',f'{a}.mp',f'list_sort({a}.xs)',f'[{num(a)},{num(a)}]',f"{{'q':{num(a)},'z':{txt(a)}}}",f'({num(a)},{txt(a)})'])
any_=lambda a:C([num,num,txt,txt,nest])(a)
def pred(a): return C([f'{num(a)}>{r.randrange(60)}',f"{txt(a)} like '%{r.randrange(9)}%'",f'{a}.s is null',f'{num(a)}%{r.randrange(2,9)}={0}',f'list_contains({a}.xs,{r.randrange(30)})',f"{a}.dt between date '2020-02-01' and date '2021-02-01'",f'{txt(a)}<>{txt(a)}',f'{num(a)} in (select k from {K} where g<{r.randrange(50)})',f'({num(a)}<9 or {txt(a)} > \'k2\')'])
def agg(a): return C([f'count(distinct {any_(a)})',f'sum({num(a)})',f'min({txt(a)})',f'max({any_(a)})',f'arg_max({any_(a)},{num(a)})',f'list({num(a)} order by {num(a)})[1:2]',f'string_agg({txt(a)},\',\' order by {a}.id)',f'median({num(a)})',f'quantile_cont({num(a)},0.3)',f'mode({num(a)})',f'approx_count_distinct({txt(a)})',f'count(*) filter ({pred(a)})',f'avg({num(a)})',f'bool_or({pred(a)})',f'histogram({num(a)}%7)',f'stddev({num(a)})',f'first({txt(a)} order by {a}.id)'])
win=lambda a:C([f'row_number() over (partition by {any_(a)} order by {num(a)},{a}.id)',f'sum({num(a)}) over (order by {a}.id rows between {r.randrange(900)} preceding and current row)',f'lag({txt(a)}) over (partition by {a}.g order by {a}.id)',f'max({num(a)}) over (partition by {txt(a)} order by {a}.ts range between interval 1 hour preceding and interval 1 hour following)',f'min({txt(a)}) over (order by {a}.id rows between 100 preceding and 50 following)',f'count(distinct {num(a)}) over (partition by {a}.g)',f'ntile(9) over (order by {num(a)},{a}.id)',f'first_value({txt(a)} ignore nulls) over (partition by {a}.g order by {a}.id)',f'quantile_cont({num(a)},0.5) over (partition by {a}.m)',f'dense_rank() over (order by {any_(a)})',f'string_agg({a}.st.b) over (partition by {a}.m order by {a}.id)'])
def wrap(x): return f'select count(*), count(distinct x::varchar) from ({x})'
def q():
    k=r.randrange(15); w=f' where {pred("a")}' if r.random()<.5 else ''
    if k<3: return f'select count(*) from (select {any_("a")} k1, {any_("a")} k2, {agg("a")} x, {agg("a")} y from {F} a{w} group by all)'
    if k==3: return f'select {agg("a")}, {agg("a")}, {agg("a")} from {F} a{w}'
    if k in(4,5): return wrap(f'select {win("a")} x from {F} a{w}')
    if k==6: return f'select count(*), {agg("a")} from {F} a {C(["left ","right ","full ",""])}join {F} b on a.{C(["id","m","u"])}=b.{C(["id","m","u"])}'.replace('a.id=b.u','a.id=b.id').replace('a.u=b.id','a.u=b.u').replace('a.m=b.u','a.m=b.m').replace('a.u=b.m','a.u=b.u')
    if k==7: return f'select count(*), sum(b.w) from {F} a {C(["left ","right ","full ","","semi ","anti ","asof "])}join {K} b on '.replace('semi join','semi join').replace('sum(b.w)','max(a.id)')+C(['a.s=b.s','a.g=b.g and a.m>b.k','a.dt=b.dt and a.g=b.g','a.m=b.k'])
    if k==8: return f'select count(*), sum(b.w) from {F} a asof join {K} b on a.g=b.g and a.dt>=b.dt'
    if k==9: return wrap(f'select {any_("a")} x from {F} a{w} {C(["union","intersect","except","union all"])} select {any_("a")} from {F} a').replace('count(distinct x::varchar)','max(x::varchar)')
    if k==10: return wrap(f'select {any_("a")} x from {F} a{w} order by {any_("a")}, {num("a")} limit {C([10,5000,100000])}')
    if k==11: return f'select count(*), max(v) from (select a.id, {any_("a")} z, unnest(a.xs) v from {F} a{w}) t {C(["",f"join {K} b on t.v=b.g",f"left join {K} b on t.v=b.k and t.id%9=b.g"])}'
    if k==12: return f'select count(*), {C(["max(v)","count(distinct v)","min(o)"])} from {L} a, {C(["unnest(a.ss)","unnest(a.xs)","unnest(string_split(a.tx,chr(32)))","unnest(list_distinct(a.ss))","unnest(list_sort(a.xs))","unnest(list_transform(a.xs, lambda x: x+1))"])} with ordinality u(v,o) {C(["",f"join {K} b on u.o=b.k",f"where exists (select 1 from {K} b where b.k=u.o)"])}'
    if k==13: return f'select {C(["len(list_distinct(ss))","len(list_filter(xs, lambda x: x>3))","list_sum(xs)","length(replace(tx,chr(32),chr(45)))","len(string_split(tx,chr(32)))","length(array_to_string(ss,chr(44)))","len(list_reverse_sort(ss))","list_position(ss,chr(48))","len(list_zip(xs,ss))","len(regexp_extract_all(tx,chr(119)))","len(list_concat(xs,xs))","len(list_intersect(xs,[1,2,3]))","length(xs::varchar)","len(xs::varchar::int[])","length(reverse(tx))","list_unique(ss)","len(to_json(xs)::varchar)","len(list_slice(ss,5,90000))","length(translate(tx,chr(119),chr(120)))","len(list_grade_up(xs))"])} from {L}'
    return f'select count(*), sum(c) from (select a.g, (select count(*) from {K} b where b.g=a.g and b.k>a.m%{r.randrange(5,3000)}) c from {F} a{w})'
c=duckdb.connect(config={'threads':4,'memory_limit':'2GB'}); T=time.time(); m=slow=0; tot=[0,0]
for i in range(n):
    if time.time()-T>float(os.environ.get('MAX','85')): break
    s=q(); t=time.time()
    tm=threading.Timer(3,c.interrupt); tm.start()
    try: w=c.execute(s).fetchall(); a=time.time()-t
    except BaseException as e: tm.cancel(); continue
    tm.cancel(); lim=max(6,min(25,a*30))
    try: p=subprocess.run([B,'--no-init','--workers','4','--memory','3000',s],capture_output=True,text=True,timeout=lim); e=p.stderr; o=float(re.search(r'time_us=(\d+)',e)[1])/1e6 if 'time_us=' in e else None
    except subprocess.TimeoutExpired: o=lim
    m+=1
    if o is None: print('REFUSED',e[:150].strip(),'|',s.replace(D+'/','')[:300],flush=True); continue
    tot[0]+=a; tot[1]+=o
    if o>.25 and o>a*6: slow+=1; print(f'SLOW {o:.2f} against {a:.2f} s',s.replace(D+'/',''),flush=True)
sys.stdout.flush(); print(seed,m,'queries, DuckDB %.1f s, ours %.1f s, %d far slower'%(*tot,slow)); sys.exit(slow>0)
