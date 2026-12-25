# statistics.py BINARY SEED N: random medians, quantiles, modes, histograms and so on, over groups, windows and lists, through iceblood and DuckDB.
# Needs compare.py's table. The approximate ones are compared with exact ones, and by how far they may be off.
import random,re,subprocess,sys,os,tempfile,duckdb,csv,io,collections
from concurrent.futures import ThreadPoolExecutor
LAKE=os.path.join(tempfile.gettempdir(),'iceblood-functions','lake')
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(SEED); con=duckdb.connect(); con.execute("set timezone='UTC'")
con.execute(f"create table f as from '{LAKE}/f.parquet'")
WAY=['n','m','w','d','e','cast(n as decimal(9,2))','cast(w as decimal(25,1))','day','ts','tz','tod','n%3','d*0','m-5']
ANY=WAY+['s','t','l','ok','b','n%2=0','[n%3]',"{'a':m%2,'b':ok}"]
def share(up=False):
    q=R.choice(['0','1','0.5','0.25','0.1','0.9','0.333','0.99',f'{R.random():.4f}'])
    return q if up or R.random()<.8 or q=='0' else '-'+q
def shares(up=False):
    if R.random()<.6: return share(up)
    k=[share(True) for _ in range(R.randrange(0,4))]; s='-' if not up and R.random()<.2 else ''
    return '['+','.join(s+x for x in k)+']' if k else '[]'
def call(over='',lists=False):
    g=R.choice(['median','median','quantile_cont','quantile_cont','quantile_disc','quantile','mode','mad','entropy','histogram','bins','avg','within','reservoir_quantile'])
    x=R.choice(WAY if g in('quantile_cont','avg') else ANY); d='distinct ' if R.random()<.15 and not over else ''; f=f' filter (where {R.choice(["ok","n>1","d>0","m=3","id<0"])})' if R.random()<.2 else ''; t=f+over
    if lists and g in('within','avg','reservoir_quantile','bins','quantile'): g='median'
    if lists: d=t=''
    if g in('quantile_cont','quantile_disc') and not lists and R.random()<.3: return g,f"{g}({d}{x},{shares(True).replace("[]","1")} order by {x}{R.choice(['',' desc',' desc nulls last'])}){t}"
    if g=='mad': x=R.choice([y for y in WAY if y not in('day','ts','tz','tod')])
    if g=='within':
        if over: g='mode'
        else:
            h=R.choice(['percentile_cont','percentile_disc','mode']); y=R.choice(WAY if h=='percentile_cont' else ANY)
            return ('mode' if h=='mode' else h),f"{h}({'' if h=='mode' else shares(True).replace('[]','1')}) within group (order by {y}{R.choice(['',' desc']) if h!='mode' else ''}){f}"
    if g=='bins':
        x,b=R.choice([('w','[1,100,-5]'),('d','[0.5,1,1,100]'),('s',"['a','m','x']"),('cast(n as decimal(9,2))','[1,2.5]'),('n%3=0','[true]'),('w','[]')]); g=R.choice(['histogram','histogram_exact'])
        return g,f'{g}({d}{x},{b}){t}'
    if g in('quantile_cont','quantile_disc','quantile'): return g,(f"list_aggregate({x},'{g}',{shares()})" if lists else f'{g}({d}{x},{shares()}){t}')
    if g=='reservoir_quantile': return g,f'{g}({d}{x if x not in("ok","b","s","t","l","[n%3]","n%2=0") and x[0]!="{" and x not in("day","ts","tz","tod") else "n"},{shares(True)}){t}'
    return g,(f'list_{g}({x})' if lists else f'{g}({d}{x}){t}')
def mixed():
    # One list for several, with aggregates of other kinds beside it, after which they are filtered.
    x=R.choice([y for y in ANY if y[0]!='{']); all=[f'entropy({x})',f'histogram({x})',f'list_count(list({x}))','count(*)','count(d)','sum(n)','min(s)','max(ts)','count(*) filter (where n>1)','bool_or(ok)','sum(e)','avg(n)','avg(w)','avg(cast(n as decimal(12,3)))','avg(m) filter (where n>1)','count(distinct m)','bit_xor(n)','sum(distinct n)']
    k=R.choice(['','m','n','m,n','ok','id%50']); w=R.choice(['','','where n>1','where id<0']); some=R.sample(all[:2],R.choice([1,2]))+R.sample(all[2:],R.randrange(5)); R.shuffle(some)
    h=R.choice(['','','having count(*)>2',f'having entropy({x})>0.5'])
    return ['mixed'],k,'['+','.join(f'({y})::varchar' for y in some)+']',f"from f {w}{f' group by {k} {h} order by '+','.join(str(i+1) for i in range(k.count(',')+1)) if k else ''}"
# Values of every type that has an end of its own, near that end, for lines that leave it.
TYPED=[f'({e})::{t}' for t,e in [('tinyint','id%120'),('utinyint','abs(id)%250'),('smallint','(id%5)*8000'),('usmallint','abs(id)%5*16000'),('integer','(id%5)*536870000'),('uinteger','abs(id)%4*1431655000'),('bigint','(id%5)*2305843009213693900'),('ubigint','(abs(id)%4)::hugeint*6148914691236517000'),('hugeint','w'),('uhugeint','abs(id)'),('timestamp_s','ts'),('timestamp_ms','ts')]]
def lines():
    # Orders without ties, as DuckDB takes any of the equal rows.
    k=R.choice(['','m','ok']); by=R.choice(['id','-id','id*1.5','case when id%7<>0 then id end','id*id*1000003','cast(id as decimal(20,3))'])
    x=R.choice([y for y in WAY if y!='tod']+TYPED); x=R.choice([x,x,f'case when id%{R.choice([2,3,5])}=0 then {x} end',f'case when id%{R.choice([11,40])}=0 then {x} end']); q=R.random()
    if q<.4: return ['fill'],'id',f"fill({x}) over ({f'partition by {k} ' if k else ''}order by {by} {R.choice(['','desc','nulls first'])})",'from f order by 1'
    g=f" from f{f' group by {k} order by 1' if k else ''}"
    if q<.6: return ['lttb'],k,f"lttb({R.choice(['id','ts','day','n','d*0+id'])},{R.choice(['n','m','w','id%7','e'])},{R.choice([2,3,4,7,20,1000])} order by id)",g
    f=R.choice(['arg_min_null','arg_max_null','arg_min_nulls_last','arg_max_nulls_last']); n=f",{R.randrange(1,6)}" if f.endswith('last') and R.random()<.5 else ''
    # Of several orders that are null, too, any row.
    return [f],k,f"{f}({R.choice(ANY)},{R.choice(['id','-id',f'nullif(id,{R.randrange(60)})'])}{n})",g
def make():
    r=R.random()
    if r>.7 and r<=.85: return lines()
    if r>.85: return mixed()
    if r<.2:
        g,x=call(R.choice([' over (partition by m)',' over (order by id rows between 3 preceding and 2 following)',' over (partition by ok order by id)',' over ()']))
        return [g],'id',x,'from f order by 1'
    if r<.35:
        g,x=call(lists=True); y=re.search(r'\((.*?)(,\'|\)$)',x).group(1); return [g],'m',x.replace(y,'l',1),f'from (select m,list({y} order by id) l from f group by m) order by 1'
    k=R.choice(['','m','n','m,n','ok']); w=R.choice(['','','where n>1','where id<0']); g,x=call()
    return [g],k,x,f"from f {w}{f' group by {k} order by '+','.join(str(i+1) for i in range(k.count(',')+1)) if k else ''}"
def about():
    k=R.choice(['','','m','ok']); x=R.choice(['w','d','e','n','day','ts','cast(w as decimal(25,1))']); q=R.random()
    return ['approx_quantile'],k,f'approx_quantile({x},{q:.3f})',f"from f{f' group by {k} order by 1' if k else ''}",f'min({x}),max({x}),quantile_disc({x},{max(q-.04,0):.3f}),quantile_disc({x},{min(q+.04,1):.3f})'
def count():
    k=R.choice(['','','m','ok']); x=R.choice(ANY)
    return ['approx_count_distinct'],k,f'approx_count_distinct({x})',f"from f{f' group by {k} order by 1' if k else ''}",f'count(distinct {x})'
work=[R.choice([about,count])() if R.random()<.1 else make() for _ in range(N)]
def ours(w):
    p=subprocess.run([B,'--folder',LAKE,f"select {w[1]+',' if w[1] else ''}{w[2]} {w[3]}"],capture_output=True,timeout=300)
    return 'ERR '+p.stderr.decode()[:200] if p.returncode else [r or [''] for r in list(csv.reader(io.StringIO(p.stdout.decode(),newline='')))[1:]]
NUM=re.compile(r'-?\d+(?:\.\d+)?(?:e[+-]?\d+)?')
def same(o,d):
    if d is None: return o=='NULL'
    if o==d: return True
    # What has no bin is under the greatest number of a column's type, and columns of 32 bits are 64 bits here.
    if NUM.sub('#',o)!=NUM.sub('#',d): return False
    return all(a==b or abs(float(a)-float(b))<=1e-12*max(abs(float(a)),abs(float(b)),1e-3) for a,b in zip(NUM.findall(o),NUM.findall(d)))
bad=fail=0; fine=collections.Counter()
with ThreadPoolExecutor(3) as ex:
    for w,o in zip(work,ex.map(ours,work)):
        near=len(w)>4; mode=w[0]==['mode'] or w[2].startswith('list_mode')
        # Among several most frequent values DuckDB takes any, we the first.
        if mode: h=w[2].replace('mode() within group (order by ','histogram(').replace('mode(','histogram('); w=(*w[:2],f"list_transform(list_filter(map_entries({h}), lambda one: struct_extract(one,'value')=list_max(map_values({h}))), lambda one: struct_extract(one,'key')::varchar)",w[3])
        q=f"select {w[1]+',' if w[1] else ''}{w[4] if near else w[2] if mode else '('+w[2]+')::varchar'} {w[3]}"
        try: d=con.execute(q).fetchall()
        except Exception as e:
            d='ERR '+str(e)[:160].replace('\n',' ')
            if 'INTERNAL' in d or 'invalidated' in d: con=duckdb.connect(); con.execute("set timezone='UTC'"); con.execute(f"create table f as from '{LAKE}/f.parquet'"); fail+=1; continue
        if isinstance(o,str) and isinstance(d,str): fail+=1; continue
        k=len(w[1].split(',')) if w[1] else 0
        if isinstance(o,str) or isinstance(d,str): why=(o if isinstance(o,str) else 'ok',d if isinstance(d,str) else 'ok')
        elif len(o)!=len(d): why=(len(o),len(d))
        elif w[0][0]=='approx_quantile':
            # As text of one length the least and the greatest sort as they do, and numbers become numbers.
            def key(v):
                try: return (0,float(v),'')
                except ValueError: return (1,0,str(v).replace('+00:00',''))
            why=next(((a,b) for a,b in zip(o,d) if not (a[k]=='NULL' and b[k] is None or a[k]!='NULL' and key(str(b[k+2]))<=key(a[k])<=key(str(b[k+3])))),None)
            if why and re.search('NULL|nan|inf',str(why)): why=None
        elif mode: why=next(((a,b) for a,b in zip(o,d) if not (a[k]=='NULL' and b[k] is None or any(same(a[k],x) for x in b[k] or []))),None)
        else: why=next(((a,b) for a,b in zip(o,d) if not same(a[k],b[k] if b[k] is None else str(b[k]))),None)
        if why is None: fine.update(w[0]); continue
        bad+=1
        if bad<16: print('BAD',q,'| ours',why[0],'| duck',why[1])
print('queries',N,'bad',bad,'both fail',fail,dict(fine))
