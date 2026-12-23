# filters.py BIN LAKE SEED COUNT [same] [OPTIONS]: random filters that say nothing about a column's range (LIKE '%x%', functions,
# comparisons of two columns), alone and with ranges, over TPC-H tables. Answers are compared with DuckDB's, or with
# those of `--without screen` if `same`: for tables with deletes, and for s3:// paths. Ends with the bytes read both ways.
# OPTIONS go to iceblood; `--payload late` makes every filter run before the other columns are read.
import sys,os,random,re,subprocess,csv,io
b,lake,seed,count=sys.argv[1],sys.argv[2],int(sys.argv[3]),int(sys.argv[4]); same_only='same' in sys.argv[5:]; opts=[x for x in sys.argv[5:] if x!='same']
if not same_only:
    sys.argv=['cmp.py',b,lake,'/nonexistent',*opts]
    exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'cmp.py')).read())
rnd=random.Random(seed); pick=rnd.choice
T={'lineitem':dict(key=['l_orderkey','l_partkey','l_suppkey','l_linenumber'],num=['l_quantity','l_extendedprice','l_discount','l_tax'],date=['l_shipdate','l_commitdate','l_receiptdate'],text=['l_shipmode','l_shipinstruct','l_comment','l_returnflag']),
   'orders':dict(key=['o_orderkey','o_custkey','o_shippriority'],num=['o_totalprice'],date=['o_orderdate'],text=['o_orderpriority','o_comment','o_clerk','o_orderstatus'])}
BITS=['%ZZ%','%AIR%','%a%e%','%special%requests%','%BACK%','%0001%','_%x_','%furiously%','R%','%G%']
def odd(t):
    c=T[t]; k=rnd.randrange(8); s=pick(c['text'])
    if k==0: return f"{s} {pick(['like','not like','ilike'])} '{pick(BITS)}'"
    if k==1: return f"length({s}) {pick(['>','<','='])} {rnd.choice([1,4,7,12,20,30,60])}"
    if k==2 and len(c['date'])>1: x,y=rnd.sample(c['date'],2); return f"{x} {pick(['<','>','='])} {y} + {rnd.choice([0,1,30,60,85])}"
    if k==3: return f"{pick(c['key'])} % {rnd.choice([2,7,1000,50000])} = {rnd.choice([0,1])}"
    if k==4: return f"{pick(c['num'])} * 2 {pick(['<','>'])} {pick(c['key'])}"
    if k==5: return f"case when {pick(c['num'])} > {rnd.choice([0.05,10,1000,100000])} then {s} else 'none' end like '{pick(BITS)}'"
    if k==6: return f"upper({s}) in ('MAIL','SHIP','NONE','F') "
    return f"month({pick(c['date'])}) = {rnd.randint(1,12)}"
def plain(t):
    c=T[t]
    return pick([f"{pick(c['date'])} {pick(['<','>='])} date '{rnd.randint(1992,1998)}-0{rnd.randint(1,9)}-15'",f"{pick(c['num'])} < {rnd.choice([0.03,5,2000,200000])}",f"{c['key'][0]} between {(a:=rnd.randint(1,6000000))} and {a+rnd.choice([10,10000,3000000])}"])
def where(t):
    parts=[odd(t) for _ in range(pick([1,1,2,3]))]+[plain(t) for _ in range(pick([0,0,1,2]))]
    rnd.shuffle(parts)
    if len(parts)>1 and rnd.random()<.3: parts=[f'({parts[0]} or {parts[1]})']+parts[2:]
    if rnd.random()<.1: parts[0]=f'not ({parts[0]})'
    return ' and '.join(parts)
def query():
    t=pick(list(T)); c=T[t]; every=sum(c.values(),[]); w=where(t); k=rnd.randrange(6)
    some=rnd.sample(every,rnd.randint(1,4))
    if k==0: return f"select count(*), {', '.join(f'min({x}), max({x}), count({x})' for x in some)} from {t} where {w}"
    if k==1: return f"select {c['text'][-1]}, count(*), sum({pick(c['num'])}) from {t} where {w} group by 1 order by 1"
    if k==2: return f"select {c['key'][0]}, {', '.join(some)} from {t} where {w} order by {', '.join([c['key'][0]]+(['l_linenumber'] if t=='lineitem' else []))} limit {rnd.choice([1,20,500])}"
    if k==3: return f"select count(*), sum(l_quantity), max(o_comment) from lineitem join orders on l_orderkey = o_orderkey where {where('lineitem')} and {where('orders')}"
    if k==4: return f"select count(*) from {t} where {w}"
    return f"select sum({pick(c['num'])}), count(distinct {pick(c['key'])}) from {t} where {w} and {c['key'][0]} in (select {c['key'][0]} from {t} where {where(t)})"
def run(q,*off):
    p=subprocess.run([b,'--warehouse',lake,'--stats',*opts,*off,q],capture_output=True,text=True,timeout=120)
    if p.returncode or 'time_us' not in p.stderr: raise Exception(p.stderr.strip()[-300:] or f'rc {p.returncode}')
    n=sum(int(x) for l in p.stderr.split('\n') if 'TransportStats' in l for x in re.findall(r'[ {]bytes: (\d+)',l))
    return [r for r in csv.reader(io.StringIO(p.stdout))][1:],n
bad=moved=0; on=off=0
for i in range(count):
    q=query()
    try:
        g,n=run(q); h,m=run(q,'--without','screen'); on+=n; off+=m; moved+=n!=m
        ok=g==h if same_only else all(eq(a,x:=duck(q)) for a in (g,h))
        if same_only and not ok: ok=sorted(g)==sorted(h) or [[f'{float(v):.9g}' if re.fullmatch(r'-?[\d.]+(e-?\d+)?',v) else v for v in r] for r in g]==[[f'{float(v):.9g}' if re.fullmatch(r'-?[\d.]+(e-?\d+)?',v) else v for v in r] for r in h]
    except Exception as e: ok=False; print('ERR',str(e)[:200].replace('\n',' '))
    if not ok: bad+=1; print('BAD',i,q,flush=True)
print(f'queries {count} bad {bad}; bytes differ in {moved}: {on:,} with, {off:,} without')
