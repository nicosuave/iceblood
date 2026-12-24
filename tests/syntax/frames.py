# frames.py BINARY SEED N [ROWS]: random window calls with GROUPS, EXCLUDE, IGNORE NULLS, DISTINCT and an ORDER BY of their own through iceblood and DuckDB. With many ROWS frames are long.
import csv,io,os,random,subprocess,sys,tempfile,duckdb
from concurrent.futures import ThreadPoolExecutor
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); ROWS=int(sys.argv[4]) if len(sys.argv)>4 else 60; r=random.Random(SEED); one=lambda *x: r.choice(x)
D=os.path.join(tempfile.gettempdir(),'iceblood-frames'); os.makedirs(D,exist_ok=True); T=f't{ROWS}'; P=f'{D}/{T}-{SEED}.parquet'
t=random.Random(1); con=duckdb.connect()
def cell(k): return None if t.random()<.2 else t.randint(-k//3,k)
rows=[(i,cell(3),cell(ROWS//6),cell(8),cell(1000000),None if t.random()<.2 else t.choice('abcdefgh')*t.randint(0,3),None if t.random()<.2 else t.randint(0,80)/8) for i in range(ROWS)]
con.execute(f"create table {T}(id bigint, g bigint, k bigint, x bigint, y bigint, s varchar, d double)"); con.executemany(f"insert into {T} values (?,?,?,?,?,?,?)",rows)
con.execute(f"copy {T} to '{P}'")
def order(unique): return one('k','x','k desc','s','g, x','d desc nulls last','y')+(one(', id',', id desc') if unique else '')
def frame():
    u=one('rows','rows','groups','groups','range'); n=lambda: str(one(0,1,2,3,7,ROWS//3))
    if u=='range': a,b=one(('unbounded preceding','current row'),('current row','unbounded following'),('unbounded preceding','unbounded following'),('current row','current row'))
    else:
        a,b=one(('unbounded preceding',one('current row',n()+' preceding',n()+' following','unbounded following')),(n()+' preceding',one('current row',n()+' preceding',n()+' following','unbounded following')),('current row',one('current row',n()+' following','unbounded following')),(n()+' following',one(n()+' following','unbounded following')))
    return f"{u} between {a} and {b}{one('',' exclude current row',' exclude group',' exclude ties',' exclude no others')}"
def over():
    # Calls that tell rows with the same key apart need an order in which there are none.
    f=one('',*[frame() for _ in range(4)]); part=one('','','partition by g ','partition by g, x ','partition by s ')
    return f"({part}order by {order('rows' in f or r.random()<.5)} {f})", 'rows' in f
def call():
    w,rowwise=over(); unique=', id ' in w or ', id)' in w or ', id desc' in w; k=r.randrange(12); c=one('x','y','s','d','k')
    nulls=one('',' ignore nulls',' ignore nulls',' respect nulls')
    if k<4 or not unique and k in (4,5,6):
        a=one('count(*)',f'count({c})',f'sum({one("x","y","k")})',f'avg({one("x","y")})',f'min({c})',f'max({c})',f'sum(d)',f'avg(d)',f'var_samp({one("x","d")})',f'stddev_pop(d)',f'bit_xor(x)',f'bool_or(x > 3)',f'covar_pop(x, d)',f'median(x)',f'min(y) filter (x > 2)',f'sum(y) filter (s is not null)','kurtosis(x)')
        return f'{a} over {w}'
    if k in (4,5): return f"{one('first_value','last_value')}({c}{nulls}) over {w}" if r.random()<.7 else f"nth_value({c}, {r.randint(1,5)}{nulls}) over {w}"
    if k==6: return f"{one('lag','lead')}({c}{one('',f', {r.randint(-2,4)}',f', {r.randint(1,3)}, {c}')}{nulls}) over {w}"
    by=order(True)
    if k==7: return f"{one('row_number','ntile')}({{n}} order by {by}) over {w}".replace('row_number({n} ','row_number(').replace('{n}',str(r.randint(1,5)))
    if k==8: return f"{one('rank','percent_rank','cume_dist')}(order by {order(False)}) over {w}"
    if k==9: return f"{one('first_value','last_value')}({c} order by {by}{nulls}) over {w}" if r.random()<.6 else f"nth_value({c}, {r.randint(1,4)} order by {by}{nulls}) over {w}"
    # With IGNORE NULLS, DuckDB counts a row's place among all rows and then takes the one there among those with a value.
    if k==10: return f"{one('lag','lead')}({c}{one('',f', {r.randint(0,3)}',f', {r.randint(1,3)}, {c}')} order by {by}) over {w}"
    return f"{one('count','sum','min','avg')}(distinct {one('x','k')}) over {w}" if r.random()<.8 else f"count(distinct s) over {w}"
qs=[f"select id, {', '.join(call()+f' as c{i}' for i in range(r.randint(1,3)))} from {{t}} order by id" for _ in range(N)]
def ours(q):
    p=subprocess.run([B,'--folder',D,q.replace('{t}',f"'{P}'")],capture_output=True,text=True,timeout=120)
    return p.stderr.strip().split('\n')[0][:200] if p.returncode else list(csv.reader(io.StringIO(p.stdout)))[1:]
def shown(v): return 'NULL' if v is None else str(v).lower() if isinstance(v,bool) else str(v)
def same(a,b):
    if a==b: return True
    try: return abs(float(a)-float(b))<=1e-7*max(1,abs(float(b)))
    except ValueError: return False
bad=fails=more=0
with ThreadPoolExecutor(4) as ex: got=list(ex.map(ours,qs))
for q,o in zip(qs,got):
    try: d=[[shown(v) for v in x] for x in con.execute(q.replace('{t}',T)).fetchall()]
    except Exception as e: d=str(e).split('\n')[0][:200]
    if isinstance(d,str): fails+=isinstance(o,str); more+=isinstance(o,list); continue
    if isinstance(o,str): bad+=1; print(q,'\n  ours',o); continue
    off=[(x,y) for x,y in zip(o,d) if not all(map(same,x,y))]
    if off or len(o)!=len(d): bad+=1; print(q,'\n  ours, DuckDB',off[:3],len(off))
print('frames',N,'bad',bad,'both fail',fails,'only we take',more); sys.exit(bad>0)
