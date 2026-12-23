# compare.py BINARY SEED N [SETS]: random calls of scalar functions through iceblood and DuckDB, answers, nulls and errors.
# SETS are files of sets/, with commas between them. A new family of functions gets a file of its own there.
import subprocess,sys,os,tempfile,duckdb,csv,io,collections,importlib
from concurrent.futures import ThreadPoolExecutor
from sets import common
csv.field_size_limit(10**9); LAKE=os.path.join(tempfile.gettempdir(),'iceblood-functions')+'/lake'
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); SETS=sys.argv[4].split(',') if len(sys.argv)>4 else ['text']
common.R.seed(SEED); broken=[]
def connect():
    c=duckdb.connect(); c.execute("set threads=1; set timezone='UTC'"); c.execute(f"create table f as from '{LAKE}/f.parquet'"); return c
con=connect()
def near(a,b):
    # As good as equal: the last digits of a double, and zeros of either sign.
    a,b=a.strip('<>'),b.strip('<>').replace('-nan','nan')
    if a==b: return True
    try: x,y=float(a),float(b)
    except ValueError: return False
    return x==y or abs(x-y)<=4e-15*max(abs(x),abs(y))
def same(k,o,d): return o==d or k in 'xd' and isinstance(o,list) and isinstance(d,list) and len(o)==len(d) and all(near(a,b) if k=='x' else a==b or (a.strip('<>'),b.strip('<>')) in (('0.0','-0.0'),('nan','-nan')) for a,b in zip(o,d))
for s in SETS:
    m=importlib.import_module('sets.'+s)
    common.CALLS+=[(k,t,m.FILLS) for k,v in m.TEMPLATES.items() for t in v]
ALL=[(k,t) for k,t,_ in common.CALLS]
picks=[common.CALLS[i%len(ALL)] for i in range(N)]
exprs=[(k,t,common.fill(t,own)) for k,t,own in picks]
def sql(k,e): return f"select id, case when x is null then 'null' else '<'||{'hex(x)' if k=='b' else 'hex(x)' if k=='t' else '(round(x,6)+0)::varchar' if k=='r' else 'x::varchar'}||'>' end from (select id, {e} as x from f) order by id"
def ours(x):
    p=subprocess.run([B,'--warehouse',LAKE,sql(x[0],x[2])],capture_output=True,timeout=60)
    if p.returncode: return 'ERR '+p.stderr.decode()[:200]
    if not p.stdout: return "ERR no output "+p.stderr.decode()[:200]
    return [r[1] if len(r)>1 else r for r in csv.reader(io.StringIO(p.stdout.decode(),newline=''))][1:]
bad=0;errs=collections.Counter();ok=collections.Counter();seen=collections.Counter()
with ThreadPoolExecutor(3) as ex:
    for x,o in zip(exprs,ex.map(ours,exprs)):
        try: d=[r[1] for r in con.execute(sql(x[0],x[2])).fetchall()]
        except Exception as e:
            d='ERR '+str(e)[:160].replace('\n',' ')
            if 'INTERNAL' in d or 'FATAL' in d:
                # A bug of DuckDB's, after which it takes no more queries.
                broken.append((x[2],d)); con=connect(); continue
        if isinstance(o,str) and isinstance(d,str): errs[x[1]]+=1; continue
        # DuckDB refuses these lengths and offsets, some calls it can't choose a type for, and whole numbers that leave their 64 bits. We take them.
        if isinstance(d,str) and ('outside of supported range' in d or 'best candidate' in d or 'INT32' in d and 'odds' in SETS or ('numbers' in SETS or 'others' in SETS) and ('Overflow' in d or 'No function matches' in d)): continue
        if same(x[0],o,d): ok[x[1]]+=1; continue
        bad+=1; seen[x[1]]+=1
        if seen[x[1]]==1 and len(seen)<25:
            if isinstance(o,str) or isinstance(d,str): print('BAD',x[2],'| ours',o if isinstance(o,str) else 'ok','| duck',d if isinstance(d,str) else 'ok')
            else:
                i=next(i for i in range(len(d)) if i>=len(o) or not same(x[0],[o[i]],[d[i]])); print('BAD',x[2],'| row',con.execute(f'select s,t,u,n,m,d,b from f where id={i}').fetchall()[0],'| ours',o[i] if i<len(o) else None,'| duck',d[i])
if broken: print('DuckDB broke on',len(broken),'such as',broken[0])
never=[t for k,t in ALL if errs[t] and not ok[t] and not seen[t]]
print('calls',N,'bad',bad,'both fail',sum(errs.values()),'only ever failed:',never)
