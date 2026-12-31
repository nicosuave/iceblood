# edge_shapes.py BIN SEED N: random window frames, aggregates of pairs with FILTER, arg_min(DISTINCT x, y, n), captures of
# regexes, and filters that can fail over joins, EXCEPT, INTERSECT and arg_max, against DuckDB. First, that deep nesting is
# refused.
import sys,os,random,duckdb,re
B,seed,N=os.path.realpath(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); D=duckdb.connect()
def norm(v):
    if isinstance(v,float): return "nan" if v!=v else "%.9g"%v if abs(v)>1e-11 else "0"
    if isinstance(v,list): return [norm(x) for x in v]
    return v if v is None else str(v)
def frame():
    e=[("unbounded preceding",-99)]+[(f"{k} preceding",-k) for k in range(1,5)]+[("current row",0)]+[(f"{k} following",k) for k in range(1,5)]+[("unbounded following",99)]
    while 1:
        a,b=R.choice(e[:-1]),R.choice(e[1:])
        if a[1]<=b[1]: break
    x=R.choice(["","",""," exclude current row"," exclude ties"," exclude group"])
    kind='rows' if any(k in a[0]+b[0] for k in '1234') else R.choice(['rows','range'])
    return f"{kind} between {a[0]} and {b[0]}{x}"
def rows(n): return ",".join(f"({i},{R.randint(0,2)},{R.choice(['null']+[str(R.randint(0,6))]*8)},{R.choice(['null']+[str(R.randint(-9,9))]*8)},{R.choice(['null']+[repr(R.choice(['a','b','ab','c'])) ]*8)},{R.choice(['null']+[str(R.randint(-9*10**36,9*10**36))]*8)})" for i in range(n))
def window():
    t=f"(values {rows(R.randint(1,40))}) t(i,g,x,y,s,w)"
    fr=frame()
    o=f"over ({R.choice(['','partition by g '])}order by i {fr})"
    f=R.choice(["","","filter (where x>2) ","filter (where y<>0) "])
    a=R.choice(["sum(x)","sum(w::decimal(38,0))","avg(x)","sum(distinct x)","count(distinct x)","avg(distinct y)","sum(distinct w::decimal(38,0))","covar_pop(x,y)","covar_samp(x,y)","corr(x,y)","count(y)","list(distinct x order by y,x)","sum(x::decimal(10,2))","median(x)","string_agg(distinct s,',' order by s)","count(x)"])
    if "exclude" in fr and "order by" in a: a="sum(x)"
    return f"select i,{a} {f}{o} v from {t} order by i"
def argd():
    # Distinct numbers to go by, so that no ties are left to chance.
    n=R.randint(1,20); ks=[R.randint(0,8) for _ in range(n)]
    m={k:R.choice("abc") for k in range(9)}
    t="(values "+",".join(f"({i},{R.randint(0,1)},'{m[k]}',{k})" for i,k in enumerate(ks))+") t(i,g,v,k)"
    c=f"{R.choice(['arg_min','arg_max'])}(distinct v,k,{R.randint(1,4)})"
    return R.choice([f"select i,{c} over (order by i rows between {R.choice(['unbounded','2','4'])} preceding and {R.choice(['current row','1 following','unbounded following'])}) v from {t} order by i",f"select g,{c} v from {t} group by g order by g"])
def group():
    t=f"(values {rows(R.randint(1,40))}) t(i,g,x,y,s,w)"
    return f"select g,{R.choice(['covar_pop','covar_samp','corr'])}(x,y) filter (where {R.choice(['x>2','y<>0','s=\'a\'','w>0'])}) a, {R.choice(['quantile_cont(w::decimal(38,0),0.%d)'%R.randint(0,9),'median(w::decimal(38,2)/1)','median(x)'])} b from {t} group by g order by g"
def regex():
    def p(d):
        k=R.random()
        if d==0 or k<.35: return R.choice(["a","b","c","ab","bc","x","[ab]"])
        if k<.55: return f"({p(d-1)})"
        if k<.7: return f"(?:{p(d-1)}|{p(d-1)})"
        if k<.8: return f"(?:{p(d-1)}|({p(d-1)}))"
        if k<.88: return f"(?:{p(d-1)}){R.choice('?*+')}"
        if k<.92: return f"({p(d-1)})?"
        return p(d-1)+p(d-1)
    e=R.choice(["^",""])+"".join(p(2) for _ in range(R.randint(1,4)))+R.choice(["$",""])
    n=re.compile(e).groups; g=R.randint(0,n)
    ts=",".join(f"({i},'{''.join(R.choice('abcx') for _ in range(R.randint(0,7)))}')" for i in range(30))
    return f"select i, regexp_extract(s,'{e}',{g}) a, regexp_replace(s,'{e}','<\\\\{min(g,9)}>','g') b from (values {ts}) t(i,s) order by i"
def joins():
    a=",".join(f"({R.randint(0,5)},{R.randint(0,5)})" for _ in range(8)); b=",".join(f"({R.randint(0,5)},{R.randint(0,5)})" for _ in range(8))
    f=R.choice(["60//(a.k+1)>20","cast(a.k as tinyint)+1>2","(a.k*2)::smallint<6","60//(b.k+1)>20","(a.k+1=3 and b.v+1=2) or (a.k=1 and b.v>1)","a.k-3>0 or a.k=0"])
    j=R.choice(["join","left join"]); 
    if R.random()<.3:
        return f"with a(k,v) as (values {a}), b(k,v) as (values {b}) select a.k,a.v from a where {R.choice(['','not '])}exists (select 1 from b where a.k=b.k) and {f if 'b.' not in f else 'a.k+1>2'} order by all"
    return f"with a(k,v) as (values {a}), b(k,v) as (values {b}) select a.k,a.v,b.v from a {j} b on a.k=b.k where {f} order by all"
def pairs(n,top=5): return ",".join(f"({R.randint(0,top)},{R.randint(0,5)})" for _ in range(n))
def sets():
    f=R.choice(["60//(k-1)>20","k+1<4","cast(k as tinyint)*2>3","k<3 and 12//(k-5)<0"])
    # The branches agree on the rows that fail, or neither has them.
    return f"select * from (select k,v from (values {pairs(8,0) if '(k-1)' in f else pairs(8,4)}) a(k,v) {R.choice(['except','intersect','except all','intersect all','union all'])} select k,v from (values {pairs(8,0) if '(k-1)' in f else pairs(8,4)}) b(k,v)) where {f} order by all"
def best():
    ks=R.sample(range(20),R.randint(1,9)); rows=",".join(f"({k},{R.choice(['null','1','2','3','4'])})" for k in ks)
    return f"select {R.choice(['arg_max','arg_min'])}({R.choice(['12//x','x+1','cast(x as tinyint)','x::varchar'])},t.k) {R.choice(['','filter (where x>1)'])} from (values {rows}) t(k,x) {R.choice(['','join (values '+','.join(f'({k})' for k in range(0,20,2))+') u(k) on t.k=u.k'])}"
KINDS=[window,window,window,argd,group,regex,regex,joins,sets,best]
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),"../../python/src")); os.environ["ICEBLOOD_BINARY"]=B
import iceblood
S=iceblood.connect(init=False); bad=err=0; seen={}
# What is nested 2,500 times is refused, before the stack runs out.
for a,o,m,c in [("select ","sum(1) over (rows ","1"," preceding)"),("select ","sum(1) over (partition by ","1",")"),("select 1 group by ","grouping sets (","1",")"),("select 1 group by grouping sets (","(","1",")"),("select ","(","1",")"),("select ","abs(","1",")"),("copy (select 1 a) to '/nowhere/x.parquet' (field_ids ","{a: ","1","}")]:
    q=a+o*2500+m+c*2500+")"*(a.count("(")-a.count(")"))
    try: S.execute(q); e="no error"
    except Exception as x: e=str(x)
    if "nested too deeply" not in e: seen["nested",o]=1; print("FAIL nested",o,e[:200])
for n in range(N):
    k=R.choice(KINDS); q=k()
    try: want=[tuple(norm(x) for x in r) for r in D.execute(q).fetchall()]
    except Exception as e: want=e
    try: got=[tuple(norm(x) for x in r) for r in S.execute(q).fetchall()]
    except Exception as e: got=e
    if isinstance(want,Exception) or isinstance(got,Exception):
        err+=1
        if isinstance(want,Exception)!=isinstance(got,Exception):
            key=(k.__name__,str(got if isinstance(got,Exception) else want)[:60]); seen[key]=seen.get(key,0)+1
            if seen[key]==1: print("FAIL one engine",k.__name__,"ice:",str(got)[:200],"duck:",str(want)[:200],"\n   ",q[:700])
        continue
    if want!=got:
        bad+=1
        if bad<6: print("BAD",k.__name__,q[:1500],"\n  want",[x for x,y in zip(want,got) if x!=y][:4],"\n  got ",[y for x,y in zip(want,got) if x!=y][:4],len(want),len(got))
print(f"{N} queries, {bad} differ, {sum(seen.values())} fail in one engine only, {err-sum(seen.values())} in both"); sys.exit(bool(bad or seen))
