# aggregates.py BINARY SEED N [big]: random aggregates and windows through iceblood and DuckDB. With `big`, over speed.py's
# table of 3 million rows, half of them with little memory so that groups go to disk.
import random,re,subprocess,sys,os,tempfile,duckdb,csv,io,collections,math
from concurrent.futures import ThreadPoolExecutor
ROOT=os.path.join(tempfile.gettempdir(),'iceblood-functions')
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); BIG=len(sys.argv)>4
LAKE=ROOT+('/big' if BIG else '/lake'); R=random.Random(SEED); con=duckdb.connect(); con.execute("set timezone='UTC'")
con.execute(f"create table f as from '{LAKE}/{"t/data/*" if BIG else "f"}.parquet'"); HAVE={r[0] for r in con.execute('describe f').fetchall()}
NOT_COLUMNS={'round','cast','as','decimal','null','double','bigint','is'}
def pick(xs): return R.choice([x for x in xs if set(re.findall('[a-z]+',x))-NOT_COLUMNS<=HAVE])
def number(): return pick(['n','m','d','e','n*0.5','d*e','n+m','round(d)','cast(n as decimal(9,2))','null::double','m*0','d'])
def whole(): return pick(['n','m','w','n*m','n+7','null::bigint'])
def truth(): return pick(['ok','n>1','d>0','m=3','n is null','m<9'])
ONE=['var_pop','stddev_pop','sem','skewness','kurtosis','kurtosis_pop','product','fsum','kahan_sum','favg','geomean','var_samp','stddev','avg','sum']
TWO=['covar_pop','covar_samp','corr','regr_count','regr_avgx','regr_avgy','regr_sxx','regr_syy','regr_sxy','regr_slope','regr_intercept','regr_r2','wavg','weighted_avg']
def call(over=''):
    r=R.random(); d='distinct ' if R.random()<.2 and not over else ''; f=f' filter (where {truth()})' if R.random()<.2 else ''
    if r<.4: g=R.choice(ONE); x='n/4.0' if g=='product' and BIG else number(); return g,f'{g}({"" if g in("geomean","sem") else d}{x}){f}{over}'
    if r<.7: g=R.choice(TWO); return g,f'{g}({number()},{number()}){f}{over}'
    if r<.83: g=R.choice(['bit_and','bit_or','bit_xor']); return g,f'{g}({d}{whole()}){f}{over}'
    g=R.choice(['bool_and','bool_or','count_if','countif']); return g,f'{g}({"" if over else d}{truth()}){f}{over}'
def frame():
    a=R.choice(['unbounded preceding','2 preceding','current row','1 following']); b=R.choice(['unbounded following','current row','3 following']) if a!='1 following' else R.choice(['unbounded following','3 following'])
    return f' rows between {a} and {b}' if R.random()<.7 else ''
def make():
    if not BIG and R.random()<.35:
        over=f' over ({R.choice(["","partition by m","partition by s"])} order by id{frame()})' if R.random()<.8 else ' over (partition by m)'
        g,x=('nth_value',f'nth_value({pick(["n","s","d"])},{R.choice([1,2,3,0,-1,"null"])}){over}') if R.random()<.2 else call(over)
        return [g],f'select id,{x} from f order by 1'
    cs=[call() for _ in range(R.randrange(1,4))]
    keys=R.choice(['','m','n','m,n','ok','n%3'] if not BIG else ['','id%200000','id%7','id%1000000'])
    where=R.choice(['','',f' where {truth()}',' where id<0'])
    return [g for g,_ in cs],f"select {keys+',' if keys else ''}{','.join(x for _,x in cs)} from f{where}{f' group by {keys}' if keys and not BIG else ' group by 1' if keys else ''}{' order by '+','.join(str(i+1) for i in range(keys.count(',')+1)) if keys else ''}"
work=[(*make(),BIG and R.random()<.5) for _ in range(N)]
def ours(x):
    p=subprocess.run([B,'--warehouse',LAKE]+(['--memory','60'] if x[2] else [])+[x[1].replace(' from f',' from t') if BIG else x[1]],capture_output=True,timeout=300)
    if p.returncode: return 'ERR '+p.stderr.decode()[:200]
    return list(csv.reader(io.StringIO(p.stdout.decode(),newline='')))[1:]
def same(o,d):
    if d is None: return o=='NULL'
    if isinstance(d,bool): return o==str(d).lower()
    if isinstance(d,float):
        if o=='NULL': return False
        o=float(o)
        # Workers add up in another order each time, so the last digits differ, and near 0 all of them.
        return o==d or math.isnan(o) and math.isnan(d) or abs(o-d)<=1e-9*max(abs(o),abs(d)) or abs(o-d)<1e-7
    try: return o==str(d) or float(o)==float(d)
    except ValueError: return False
bad=0;fine=collections.Counter();fail=0
with ThreadPoolExecutor(1 if BIG else 3) as ex:
    for x,o in zip(work,ex.map(ours,work)):
        try: d=con.execute(x[1]).fetchall()
        except Exception as e: d='ERR '+str(e)[:160].replace('\n',' ')
        if isinstance(o,str) and isinstance(d,str): fail+=1; continue
        # DuckDB takes macros of aggregates neither with FILTER nor, if of two, over a window. We do.
        if isinstance(d,str) and ('exactly one aggregate' in d or 'is a Macro Function' in d): continue
        if isinstance(o,str) or isinstance(d,str): why=(o if isinstance(o,str) else 'ok',d if isinstance(d,str) else 'ok')
        elif len(o)!=len(d): why=(len(o),len(d))
        else: why=next(((a,b) for a,b in zip(o,d) if not all(map(same,a,b))),None)
        if why is None: fine.update(x[0]); continue
        bad+=1
        if bad<16: print('BAD',x[1],'| ours',why[0],'| duck',why[1],'| little memory' if x[2] else '')
print('queries',N,'bad',bad,'both fail',fail,'never right:',sorted(set(ONE+TWO+['bit_and','bit_or','bit_xor','bool_and','bool_or','count_if','countif']+([] if BIG else ['nth_value']))-set(fine)))
