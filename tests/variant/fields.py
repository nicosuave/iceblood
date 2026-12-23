# Reading only some fields of shredded variants, and skipping by their bounds, compared with DuckDB over the same files:
# fields.py BIN [SEED] [QUERIES] [ROWS]. With WRITE=1 in the environment the table is one that iceblood wrote from those.
import pyarrow.parquet as pq
import sys,os,shutil,datetime as dt,tempfile,random,subprocess,csv,io,re,duckdb,concurrent.futures as cf
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from tab import table,written
B=sys.argv[1]; seed=int(sys.argv[2]) if len(sys.argv)>2 else 1; M=int(sys.argv[3]) if len(sys.argv)>3 else 150; N=int(sys.argv[4]) if len(sys.argv)>4 else 20000; R=random.Random(seed)
W=os.environ.get('KEEP') or tempfile.mkdtemp(prefix='fields'); os.makedirs(W,exist_ok=True); c=duckdb.connect(); c.sql("set timezone='UTC'")
# Every field grows with the row, so that bounds are worth something, and in some stretches it is missing or of another type.
F={'a':('BIGINT','i*3'),'b':('VARCHAR',"printf('w%06d',i)"),'c':('DOUBLE','i/7'),'d':('DATE',"date '2020-01-01'+(i//50)::int"),'t':('TIMESTAMP',"timestamp '2020-01-01'+to_seconds(i*61)"),'m':('DECIMAL(12,2)','(i*0.25)::decimal(12,2)'),'n':('INTEGER','(i%1000)::int')}
odd=["'zz'::variant","7::variant","2.5::double::variant","null::variant","{'x':1}::variant","[1,2]::variant","true::variant","1.25::decimal(5,2)::variant"]
# Half of the runs have only what can be cast to numbers, so that casts don't fail.
if seed%2: odd=["'7'::variant","7::variant","2.5::double::variant","null::variant","1.25::decimal(5,2)::variant"]
def field(k):
    e=f"({F[k][1]})::variant"
    for _ in range(R.choice([0,0,1,2])):
        lo=R.randrange(3*N); e=f"case when i between {lo} and {lo+R.choice([5,500,5000])} and i%{R.choice([1,3,97])}=0 then {R.choice(odd)} else {e} end"
    return e
def obj(d=0):
    ks=[k for k in F if R.random()<.8] or ['a']
    p=[f"'{k}': {field(k)}" for k in ks]
    if d<2: p.append(f"'o': {obj(d+1)}")
    if d==0: p+=["'l': [{'x':i,'y':'e'||i},{'x':-i}]::variant","'pad': repeat(md5(i::varchar),4)::variant"]
    return '{'+', '.join(p)+'}'
def shape(d=0):
    p=[f'"{k}" {F[k][0]}' for k in F if R.random()<.75] or ['"a" BIGINT']
    if d<2 and R.random()<.8: p.append(f'"o" {shape(d+1)}')
    if d==0 and R.random()<.7: p.append('"l" STRUCT(x BIGINT, y VARCHAR)[]')
    if d==0 and R.random()<.7: p.append('"pad" VARCHAR')
    return 'STRUCT('+', '.join(p)+')'
E=obj(); files=[]
for f in range(3):
    p=f'{W}/f{f}.parquet'; q=f'{W}/q.parquet'; lo=R.randrange(3*N)
    c.execute(f"copy (select i id, case when i between {lo} and {lo+300} then {R.choice(odd)} when i%501=0 then null else {E}::variant end v from range({f*N},{(f+1)*N}) r(i)) to '{q}' (format parquet, shredding {{'v':'{shape()}'}})")
    x=pq.read_table(q); c.execute(('create table t as ' if f==0 else 'insert into t ')+f"select * from '{q}'")
    pq.write_table(x,p,row_group_size=R.choice([3000,7000,100000]),write_page_index=R.random()<.8,data_page_size=R.choice([2000,20000]),use_dictionary=R.random()<.5,compression=R.choice(['snappy','zstd'])); files.append(p)
table(W+'/t',[{'id':1,'name':'id','type':'long','required':False},{'id':2,'name':'v','type':'variant','required':False}],files)
bad=0
if os.environ.get('WRITE'): W0=W; W,bad=written(B,W,'id bigint, v variant',3*N,N//4,c)
def path():
    s='v'
    for _ in range(R.choice([0,0,0,1,1,2])): s+=R.choice(['.o',"['o']"])
    k=R.choice(list(F)); return s+'.'+k,k
def const(k,i):
    return {'a':str(i*3+R.randint(-1,1)),'b':f"'w{i:06d}'",'c':R.choice([f'{i/7!r}::double',str(i//7),f'{i//7}.5']),'d':f"date '{dt.date(2020,1,1)+dt.timedelta(days=i//50)}'",'t':f"timestamp '{dt.datetime(2020,1,1)+dt.timedelta(seconds=i*61)}'",'m':R.choice([f'{i*0.25:.2f}',str(i//4)]),'n':str(i%1000)}[k]
def pred(d=0):
    r=R.random()
    if d<2 and r<.15: return f'({pred(d+1)} or {pred(d+1)})'
    if d<2 and r<.25: return f'({pred(d+1)} and {pred(d+1)})'
    if r<.3: return f'not {pred(d+1)}'
    s,k=path(); i=R.randrange(3*N)
    if R.random()<.6: s=f'cast({s} as {R.choice([F[k][0],F[k][0],F[k][0],"VARCHAR"]+([] if k in "bdt" else ["BIGINT","DOUBLE"]))})'
    if 'VARCHAR' in s:
        if k=='b' and R.random()<.4: return f"{s} like 'w{i//100:04d}%'"
        g=lambda i:f"'w{i:06d}'" if k=='b' else f"'{i}'"
    elif 'BIGINT' in s: g=lambda i:str(i)
    elif 'DOUBLE' in s: g=lambda i:f'{i/7!r}::double'
    else: g=lambda i:const(k,i)
    r=R.random()
    if r<.2: return f'{s} between {g(i)} and {g(i+R.choice([3,900]))}'
    if r<.35: return f'{s} in ({g(i)},{g(R.randrange(3*N))},{g(i+7)})'
    if r<.42: return f'{s} is {R.choice(["","not "])}null'
    if r<.5: return f'{s} <> {g(i)}'
    return f'{s} {R.choice(["=","=","<",">","<=",">="])} {g(i)}'
def item():
    r=R.random(); s,k=path()
    if r<.1: return 'v.l[1].x'
    if r<.15: return 'v.l[2]'
    if r<.2: return "variant_typeof(v.o)"
    if r<.25: return f"variant_type(v,'{k}')"
    if r<.3: return "variant_exists(v,'a')"
    if r<.35: return 'v.o'
    if r<.37: return 'v'
    return s
def query():
    w=' and '.join(pred() for _ in range(R.choice([1,1,2])))
    r=R.random()
    if r<.25: return f'select count(*), min(id), max(id), sum(id) from t where {w}'
    if r<.35:
        s,k=path(); return f'select {s} x, count(*) n from t where {w} group by 1 order by n desc, min(id) limit 20'
    if r<.45: return f'select id, x from (select id, v.o x, v.a y from t where {w}) where x.a is not null or y is null order by id limit 40'
    if r<.55: return f'select id, x.b, x.a from (select id, v x from t where id<{N} union all select id, v.o from t where {w}) order by id, x.b, x.a limit 40'
    return f"select id, {', '.join(item() for _ in range(R.randint(1,3)))} from t where {w} order by id limit 60"
Q=[query() for _ in range(M)]
def run(x):
    p=subprocess.run([B,'--warehouse',W,'--stats','--file','/dev/stdin'],input=x+';',capture_output=True,text=True)
    if p.returncode: return 'ERR '+p.stderr[:300],''
    return [tuple(y) for y in list(csv.reader(io.StringIO(p.stdout)))[1:]],p.stderr
pruned=0; errs=0
with cf.ThreadPoolExecutor(4) as ex: ours=list(ex.map(run,Q))
def tidy(rs): return [tuple('NULL' if v in ('',None) else re.sub(r"(?<![\w.])\.(?=\d)","0.",v.replace("''=","'': ")) for v in r) for r in rs]
for x,(o,st) in zip(Q,ours):
    try: w=c.sql(f'select columns(*)::varchar from ({x})').fetchall()
    except Exception as e: w='ERR '+str(e)[:200]
    pruned+=any(int(n) for n in re.findall(r'(?:files|groups|pages)_pruned: (\d+)',st))
    if isinstance(o,str) or isinstance(w,str):
        errs+=1
        # Which casts are tried depends on what is skipped and on the order of the filters, so only one side may fail.
        if isinstance(o,str) and not isinstance(w,str) and not ('cast(' in x and "can't become" in o): bad+=1; print('DIFF',x,'\n   duckdb',str(w)[:200],'\n   ours  ',str(o)[:300])
        continue
    if 'group by' in x: o,w=([tuple(re.sub(r'\.?0+$','',v) if '.' in (v or '') else v or '' for v in r) for r in z] for z in (o,w)) # grouping shows the plain form
    if tidy(o)!=tidy(w):
        bad+=1; k=[(a,b) for a,b in zip(tidy(w),tidy(o)) if a!=b][:1]; print('DIFF',x,len(w),len(o),'\n   ',*(str(z)[:600] for z in k))
print(M,'queries',bad,'different,',errs,'with a cast that fails, skipping in',pruned,'seed',seed)
if not os.environ.get('KEEP') and not bad: shutil.rmtree(W0 if os.environ.get('WRITE') else W)
sys.exit(bad>0)
