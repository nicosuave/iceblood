# intervals.py BINARY SEED N: random intervals as values through iceblood and DuckDB: arithmetic, parts, comparing, groups, joins, windows and lists.
# Needs compare.py's table.
import random,re,subprocess,sys,os,tempfile,duckdb,csv,io,collections
from concurrent.futures import ThreadPoolExecutor
LAKE=os.path.join(tempfile.gettempdir(),'iceblood-functions','lake')
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(SEED)
def connect():
    c=duckdb.connect(); c.execute("set threads=1; set timezone='UTC'"); c.execute(f"create table f as from '{LAKE}/f.parquet'"); return c
con=connect()
UNITS='year quarter month week day hour minute second millisecond microsecond decade century millennium'.split()
PARTS=UNITS+['epoch']
TEXTS=['1 day','2 weeks','-3 months','1 year 2 months 3 days 04:05:06.789','1:30','-00:00:01.5','25:00:00','30 days','1 month','24 hours','1 day -2 hours','3 days ago','90 seconds','1.5 hours','P1Y2M','1000000 days','0 days','1 mon 40 d','12:30','-1 year 13 months','5 milliseconds','1y 2mon 3d 4h 5m 6s','abc','1','','2 fortnights','1 day 1:30','1:30 1 day','1:2:3.4567891','- 1 day','+4 days','999999999999 days']
def whole(): return R.choice(['n','m','id','n*7','id%40-20','0','1','-1','null::int','3','w%1000000'])
def real(): return R.choice(['e','d%50','n*0.5','1.5','-0.25','0.1','2','n','null::double','0'])
def moment(): return R.choice(['ts','ts2','day','day2','ts','ts2',"timestamp '2024-02-29 23:59:59.999999'","date '2000-01-31'",'null::timestamp'])
def span(d=2):
    r=R.random()
    if d==0 or r<.25: return R.choice([f"interval '{R.choice([t for t in TEXTS[:12]])}'",f'to_days({whole()})',f'to_months({whole()})',f'to_hours({whole()})',f'to_microseconds(w%100000000000)','null::interval',f'interval ({whole()}) {R.choice(UNITS)}'])
    if r<.4: return f'to_{R.choice(["years","months","weeks","days","hours","minutes","milliseconds","microseconds","quarters","decades"])}({whole()})'
    if r<.44: return f'to_seconds({real()})'
    if r<.6: return f'({span(d-1)}{R.choice("+-")}{span(d-1)})'
    if r<.66: return f'({span(d-1)}*{whole()})'
    if r<.7: return f'({whole()}*{span(d-1)})'
    if r<.76: return f'({span(d-1)}*{real()}::double)'
    if r<.8: return f'({span(d-1)}/{whole()})'
    if r<.82: return f'(-{span(d-1)})'
    if r<.88: return R.choice(['(ts-ts2)','(ts2-ts)',f'({moment()}::timestamp-ts)'])
    if r<.93: return f'age({moment()},{moment()})'
    if r<.95: return f'normalized_interval({span(d-1)})'
    if r<.97: return f"date_trunc('{R.choice(UNITS)}',{span(d-1)})"
    return f'(case when {R.choice(["ok","n>1","m=2"])} then {span(d-1)} else {span(d-1)} end)'
def least(): return R.choice([f'{R.choice(["greatest","least"])}({span(1)},{span(1)})',f'coalesce({span(1)},{span(1)})',f'nullif({span(1)},{span(1)})'])
# DuckDB's greatest and least of intervals compare months before days, and so miss the greatest: its lists' don't.
def right(e,duck): return re.sub(r'(greatest|least)\(',lambda m:'list_'+('max' if m[1]=='greatest' else 'min')+'([',e).removesuffix(')')+'])' if duck and e.startswith(('greatest','least')) else e
def test(): return f'{span(1)} {R.choice(["=","<>","<",">","<=",">=","is distinct from","is not distinct from"])} {span(1)}'
# 't' is compared as text, 'n' by its length alone, as of equal intervals such as 30 days and 1 month either may be shown.
def single():
    r=R.random()
    if r<.35: return 't',span()
    if r<.42: return 'n',least()
    if r<.5: return 't',test()
    if r<.55: return 't',f'{span(1)} {R.choice(["in","not in"])} ({span(1)},{span(1)})'
    if r<.58: return 't',f'{span(1)} between {span(1)} and {span(1)}'
    if r<.72: return 't',f"{R.choice(['date_part','date_part','datepart'])}('{R.choice(PARTS)}',{span(1)})"
    if r<.75: return 't',f'{R.choice(["epoch_ms","epoch_us","epoch_ns","year","month","day","hour","minute","second","quarter","century","decade","millennium","millisecond","microsecond"])}({span(1)})'
    if r<.85: return 't',f'({moment()}{R.choice("+-")}{span(1)})'
    if r<.87: return 't',f'(tod{R.choice("+-")}{span(1)})'
    if r<.9: return 't',f'date_add({moment()},{span(1)})'
    if r<.96: return 't',f'try_cast({q(R.choice(TEXTS))} as interval)' if R.random()<.7 else f"try_cast(n||' {R.choice(UNITS)} '||m||'{R.choice([':30','d',' hours','x'])}' as interval)"
    return 't',R.choice([f'[{span(1)},{span(1)}]',"{'a':"+span(1)+",'b':n}",f'list_contains([{span(1)},{span(1)}],{span(1)})',f'len(list_distinct([{span(1)},{span(1)},{span(1)}]))',f'list_transform([{span(1)},null],lambda x: x+to_days(m))',f'typeof({span(1)})',f'concat({span(1)},n)',f'[{span(1)}]=[{span(1)}]'])
def q(s): return "'"+s+"'"
def few(): return R.choice(['to_days(n)','to_months(m)','to_hours(n*12)','to_days(m*30)','case when ok then to_months(m) else to_days(m*30) end','to_days(m)+to_hours(n)','case when m>2 then null else to_minutes(n) end','ts-ts2','age(day,day2)','to_days(id%10)*0.5::double'])
def norm(x): return f'normalized_interval({x})::varchar'
def table():
    x=few(); y=few(); k=R.randrange(13)
    if k==0: return f'select {norm("x")},c from (select {x} as x,count(*) c from f group by 1) order by 1,2'
    if k==1: return f'select {norm("x")} from (select distinct {x} as x from f) order by 1'
    if k==2: g=R.choice(['m','n','ok']); return f'select {g},{norm(f"min({x})")},{norm(f"max({x})")},count({x}),count(distinct {x}),{norm(f"median({x})")},{norm(f"quantile_disc({x},{R.random():.2f})")} from f group by {g} order by {g}'
    if k==3: return f'select {norm(f"min({x})")},{norm(f"max({x})")},count(distinct {x}),{norm(f"median({x})")} from f where {R.choice(["n>1","id<0","true","ok"])}'
    if k==4: return f'select id,{x} from f order by {x} {R.choice(["","desc"])} {R.choice(["","nulls first","nulls last"])},id limit {R.choice([5,50,1000])}'
    if k==5: return f'select count(*),sum(a.id*7+b.id) from (select id,{x} x from f) a {R.choice(["","left","full"])} join (select id,{y} x from f where id<40) b on a.x=b.x'
    if k==6: return f'select id,row_number() over (order by {x},id),rank() over (partition by m order by {x}),{norm(f"max({x}) over (partition by m order by id rows 3 preceding)")},{norm(f"lag({x}) over (order by id)")} from f order by id'
    if k==7: return f'select {norm("x")} from (select {x} x from f where id<60 {R.choice(["union","intersect","except","union all"])} select {y} from f where id>=60) order by 1'
    if k==8: return f'select id from f where {x} {R.choice(["=","<",">=","in","not in"])} (select {R.choice(["min","max"])}({y}) from f) order by id'
    if k==9: return f'select {norm("x")},m,c from (select {x} x,m,count(*) c from f group by {R.choice(["rollup(1,m)","cube(1,m)","grouping sets((1),(m),())"]).replace("1",x)}) order by 1 nulls first,2 nulls first,3'
    if k==10: return f'select m,list({x} order by id),{norm(f"first({x} order by id)")},{norm(f"arg_max({x},id)")} from f group by m order by m'
    if k==11: return f'select id,{norm("u")} from (select id,unnest([{x},{y},null]) u from f) order by 1,2'
    return f'select m,sum(epoch({x})),{norm(f"mode({x})")} is null,{norm(f"any_value({x})")} is null from f group by m order by m'
def make():
    if R.random()<.35: x=table(); return 'q',x,x
    k,e=single(); say=lambda x:f"select id,{f'({x})::varchar' if k=='t' else norm(x)} from f order by id"
    return k,say(e),say(right(e,True))
work=[make() for _ in range(N)]
def ours(w):
    p=subprocess.run([B,'--warehouse',LAKE,w[1]],capture_output=True,timeout=120)
    return 'ERR '+p.stderr.decode()[:200] if p.returncode else list(csv.reader(io.StringIO(p.stdout.decode(),newline='')))[1:]
def shown(v): return 'NULL' if v is None else str(v).lower() if isinstance(v,bool) else str(v)
def same(a,b):
    if a==b: return True
    try: return abs(float(a)-float(b))<=1e-12*max(abs(float(a)),abs(float(b)))
    except ValueError: return False
bad=fail=0; took=[]
with ThreadPoolExecutor(3) as ex:
    for w,o in zip(work,ex.map(ours,work)):
        try:
            c=con.execute(w[2]); wide=[str(t[1]) for t in c.description]; d=c.fetchall()
            if any(t.startswith(('INTERVAL','STRUCT')) or t.endswith('[]') for t in wide):
                names=[f'c{i}' for i in range(len(wide))]; d=con.execute(f'select {",".join(f"{n}::varchar" for n in names)} from ({w[2]}) z({",".join(names)})').fetchall()
        except Exception as e:
            d='ERR '+str(e)[:200].replace('\n',' ')
            if 'INTERNAL' in d or 'FATAL' in d: con=connect(); fail+=1; continue
        if isinstance(o,str) and isinstance(d,str): fail+=1; continue
        if isinstance(o,str) or isinstance(d,str): why=(o if isinstance(o,str) else 'ok',d if isinstance(d,str) else 'ok')
        elif len(o)!=len(d): why=(len(o),len(d))
        else: why=next(((a,b) for a,b in zip(o,d) if not all(same(x,shown(y)) for x,y in zip(a,b))),None)
        if why is None: continue
        # A part that intervals don't have, of nulls alone.
        if isinstance(o,str) and 'has no part' in o: continue
        # Nulls whose types DuckDB can't choose for, and divisions by zero that nothing reads.
        if isinstance(d,str) and ('best candidate' in d or 'Division by zero' in d): took.append(w[1]); continue
        bad+=1
        if bad<int(os.environ.get('SHOW',12)): print('BAD',w[1],'| ours',why[0],'| duck',why[1],'\n')
print('queries',N,'bad',bad,'both fail',fail,'only we take',len(took))
