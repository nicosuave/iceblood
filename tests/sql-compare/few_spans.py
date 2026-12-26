"""few_spans.py BIN SEED N: joins of up to 17 rows by inequalities, and EXISTS by <>, against DuckDB. Files with nulls and infinities, UNNEST on either side."""
import sys,random,subprocess,duckdb,csv,io,os,tempfile,collections
from concurrent.futures import ThreadPoolExecutor
B,seed,N=os.path.abspath(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3]);R=random.Random(seed);C=R.choice;c=duckdb.connect();c.execute("set threads=1; set memory_limit='1500MB'")
T=tempfile.TemporaryDirectory()
TYPES=['int','bigint','smallint','double','float','decimal(9,2)','decimal(30,3)','hugeint','date','timestamp','timestamptz','varchar','time','boolean']
def val(t,x):
    if t in('date','timestamp','timestamptz'): return f"(date '2020-01-01' + ({x})::int)::{t}"
    if t=='time': return f"(time '00:00' + to_seconds(({x})*61))"
    if t=='varchar': return f"'k'||(({x})%60)"
    if t=='boolean': return f"({x})%2=0"
    if t in('double','float'): return f"case ({x})%61 when 3 then 'nan' when 4 then 'inf' when 5 then '-inf' when 6 then -0.0 else ({x})/4.0 end::{t}"
    if t=='smallint': return f"(({x})%30000)::smallint"
    if t=='bigint': return f"case ({x})%61 when 3 then 9223372036854775807 when 4 then -9223372036854775808 else {x} end::bigint"
    return f"({x})::{t}"
files={}
def file(t,n):
    if (t,n) in files and R.random()<.6: return files[t,n]
    f=f'{T.name}/f{len(files)}_{R.randrange(10**9)}.parquet';s=C([20,300,5000]);nul=lambda e:C([e,f'if(i%{C([2,7,50])}=1,null,{e})'])
    m=[R.randrange(1,9999,2) for _ in range(3)]
    c.execute(f"copy (select i, {nul(val(t,f'(i*{m[0]})%{s}'))} p, {nul(val(t,f'(i*{m[1]})%{s}'))} a, {nul(val(t,f'(i*{m[1]})%{s}+i%{C([1,9,200])}'))} b, {nul(f'(i*{m[2]})%{C([1,3,40,900])}')} g, 't'||(i*{m[2]}%9) s, [{val(t,'i%7')},{val(t,f'i%{s}')},null][:i%4] l from range({n}) x(i)) to '{f}' (row_group_size {C([300,2048,9000])})")
    files[t,n]=f;return f
def gen():
    t=C(TYPES);op=lambda:C(['<','<=','>','>='])
    def side(n):
        f=file(t,n)
        k=R.random()
        if k<.2: return f"(select i, a, b, g, s, unnest(l) p from '{f}')"
        if k<.3: return f"(select * from '{f}' where i%3<>1)"
        return f"'{f}'"
    x,y=side(C([1,900,6000,20000,70000])),side(C([0,1,2,9,15,16,17,40]))
    if R.random()<.2: x,y=y,x
    if R.random()<.35: # EXISTS with <>
        y=side(C([1,50,6000,20000])); col=C(['p','a','s','i']); w=f"x.g = y.g and x.{col} <> y.{col}"+C(['','','',' and y.i%5<>2',' and x.i%2=0'])
        e=f"{C(['','not '])}exists (select 1 from {y} y where {w})"
        return C([f"select count(*), sum(i), min(a), max(b) from {x} x where {e}",f"select g, count(*), sum(i) from {x} x where i%9=0 or {e} group by g",f"select i, {e} from {x} x where i%7<3"])
    o=C([[f'x.p {op()} y.p'],[f'x.p {C([">",">="])} y.a',f'x.p {C(["<","<="])} y.b'],['x.p between y.a and y.b'],[f'x.a {C(["<","<="])} y.b',f'y.a {C(["<","<="])} x.b'],[f'x.p {op()} y.a',f'x.b {op()} y.b'],[f'x.p {op()} y.a',f'x.a {op()} y.b',f'x.i {op()} y.i']])[:]
    if R.random()<.15:o.append(C(['x.s<>y.s','x.i%3<>y.i%3','y.i%5>0','x.i%2=0']))
    if R.random()<.1:o.append('x.g=y.g')
    R.shuffle(o);j=C(['join','join','left join','left join','right join','full join']);on=' and '.join(o)
    k=C(['agg','rows','group','limit','two'])
    if k=='agg':return f"select count(*), sum(x.i), sum(y.i), sum(x.i*(y.i%13)), min(y.a), max(x.p), max(y.s) from {x} x {j} {y} y on {on}"
    if k=='rows':return f"select x.i, x.p, y.i, y.b, x.s, y.s from {x} x {j} {y} y on {on} where coalesce(x.i,0)%{C([1,5])}=0"
    if k=='group':return f"select y.i, y.s, count(*), count(x.i), sum(x.i), max(x.s) from {x} x {j} {y} y on {on} group by all"
    if k=='limit':return f"select x.i, y.i from {x} x {j} {y} y on {on} order by 1, 2 limit {C([1,30,5000])}"
    z=side(C([1,7,16]));return f"select count(*), sum(x.i), sum(y.i), sum(z.i) from {x} x {j} {y} y on {on} {C(['join','left join'])} {z} z on x.p {op()} z.a and x.p {op()} z.b"
def norm(v):
    if v is None or v in('NULL',''):return 'NULL'
    v=str(v).removesuffix(':00') if str(v).endswith('+00:00') else v
    if isinstance(v,bool):return str(v).lower()
    try:x='%.6g'%float(v);return '0' if x=='-0' else x
    except(ValueError,TypeError):return str(v).lower()
n=collections.Counter();Q=[]
c.execute("set timezone='UTC'")
for _ in range(N):
    q=gen()
    try:
        if c.execute(f'select count(*) from ({q})').fetchone()[0]>150000:n['too large']+=1;continue
        w=[[norm(v) for v in r] for r in c.execute(q).fetchall()]
    except duckdb.Error as e:n['duckdb refuses']+=1;n[str(e)[:60]]+=1;continue
    Q.append((q,w))
def run(q):return subprocess.run([B,'--no-init','--workers',str(1+len(q)%4),*C([[],[],['--memory','8']]),q],capture_output=True,text=True)
with ThreadPoolExecutor(3) as P:
    for (q,w),r in zip(Q,P.map(lambda x:run(x[0]),Q)):
        got=[[norm(v) for v in x or ['']] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]]
        a,b=sorted(got),sorted(w)
        if r.returncode or a!=b:
            n['bad']+=1;print('BAD',q,r.stderr[-300:],len(a),len(b),[x for x in a if x not in b][:2] if len(b)<9000 else '',[x for x in b if x not in a][:2] if len(b)<9000 else '',flush=True)
        else:n['same']+=1;n['with rows']+=bool(w and w[0][0] not in('0','NULL'))
print(seed,dict(n));sys.exit(n['bad']>0)
