# random correlated subqueries, up to three levels, against DuckDB: corr.py BIN N SEED [iceblood options]
from place import TESTS
import sys,random,subprocess,csv,io,duckdb,concurrent.futures as cf,os
R=random.Random(int(sys.argv[3])); N=int(sys.argv[2]); cnt=[0]
def val(): return R.choice(['1','2','3','4','0','null'])
def lst(): return R.choice(['null','[]']) if R.random()<.25 else '['+','.join(val() for _ in range(R.randint(1,3)))+']'
def new():
    cnt[0]+=1; return f'n{cnt[0]}'
def table():
    n=new(); k=R.randint(1,4)
    rows=','.join(f'({val()}::int,{val()}::int,{lst()}::int[])' for _ in range(k))
    return f'(values {rows}) {n}(a{n},b{n},l{n})',[f'a{n}',f'b{n}'],[f'l{n}']
def source(outer,lists):
    r=R.random()
    if r<.4 and lists:
        n=new(); return f'unnest({R.choice(lists)}) {n}(x{n})',[f'x{n}'],[]
    f,c,l=table()
    if r>.8:
        g,d,m=table(); k=R.choice(['join','left join','full join','left join'])
        on=f'{R.choice(c)}={R.choice(d)}'
        if outer and R.random()<.3 and k!='full join': on+=f' and {R.choice(d)}<={R.choice(outer)}'
        return f'{f} {k} {g} on {on}',c+d,l+m
    if r>.7 and l:
        n=new(); return f'{f}, unnest({R.choice(l)}) {n}(x{n})',c+[f'x{n}'],l
    if r>.6 and outer:
        n=new(); c2=R.choice(c); return f'(select {c2} x{n}, {R.choice(c)}+{R.choice(outer)} y{n} from {f} where {R.choice(c)}{R.choice(["<",">=","="])}{R.choice(outer)}) {n}',[f'x{n}',f'y{n}'],[]
    return f,c,l
def cond(c,outer,ol,l,d):
    r=R.random()
    if d>0 and r<.45: return sub(c+outer,ol+l,d-1)
    if r<.8 and outer: return f'{R.choice(c)}{R.choice(["=","=","<",">=","<>"," is not distinct from "])}{R.choice(outer)}'
    return f'{R.choice(c)}{R.choice(["<",">","="])}{val()}'
def sub(o,ol,d):
    r=R.random(); e=R.choice(o)
    if r<.35: return ('not ' if R.random()<.4 else '')+'exists('+q(o,ol,d,'e')+')'
    if r<.6: return f'{e} {"not " if R.random()<.4 else ""}in ('+q(o,ol,d,'v')+')'
    return f'{e}{R.choice(["=","<",">"])}('+q(o,ol,d,'s')+')'
def item(c,o,l,ol,d,agg):
    x=R.choice(c)
    if agg:
        a=R.choice(['count(*)',f'count({x})',f'sum({x})',f'max({x})',f'min({x})'])
        if o and R.random()<.2: a=f'{a}+{R.choice(o)}'
        if o and R.random()<.15: a=f'sum({x}+{R.choice(o)})'
        return a
    if d>0 and R.random()<.3: return '('+q(c+o,l+ol,d-1,'s')+')'
    if o and R.random()<.2: return f'{x}+{R.choice(o)}'
    return x
def q(o,ol,d,kind):
    f,c,l=source(o,ol)
    w=[cond(c,o,ol,l,d) for _ in range(R.choice([0,1,1,2]))]
    w=' where '+' and '.join(w) if w else ''
    r=R.random()
    if kind=='s':
        if r<.75: return f'select {item(c,o,l,ol,d,True)} from {f}{w}'
        if r<.9:
            k=R.choice(c); return f'select x from (select {k} x, count(*) n from {f}{w} group by {k}) order by n, x nulls first limit 1'
        k=R.choice(c); return f'select {k} from {f}{w} order by {",".join(c)} limit 1 offset {R.choice([0,0,1])}'
    if kind=='e' and r<.1: return f'select max({R.choice(c)}) from {f}{w} having count(*)>{R.choice([0,1])}'
    if r<.2: return f'select {R.choice(c)} from {f}{w} group by all'
    if r<.35:
        k=R.choice(c); x=R.choice(o) if o else '1'; return f'select {k} from {f}{w} {R.choice(["union all","union","except","intersect"])} select {x}'
    return f'select {item(c,o,l,ol,d,False)} from {f}{w}'
Q=[]
for _ in range(N):
    cnt[0]=0
    f,c,l=table(); its=[c[0],c[1]]+[('('+q(c,l,2,'s')+')') if R.random()<.6 else sub(c,l,2) for _ in range(R.randint(0,2))]
    w=f' where {sub(c,l,2)}' if R.random()<.5 or len(its)==2 else ''
    Q.append((f'select {", ".join(its)} from {f}{w}').replace(' group by all',''))
db=duckdb.connect(); db.execute('set threads=1')
def ask(s):
    try: r=subprocess.run([sys.argv[1],*sys.argv[4:],'--warehouse',TESTS,s],env={},capture_output=True,text=True,timeout=60)
    except subprocess.TimeoutExpired: return s,'TIMEOUT'
    return s,('ERR '+r.stderr.strip()[:300] if r.returncode else list(csv.reader(io.StringIO(r.stdout)))[1:])
bad=ref=err=0
with cf.ThreadPoolExecutor(4) as ex:
    for s,g in ex.map(ask,Q):
        try: w=[['NULL' if x is None else {True:'true',False:'false'}.get(x,str(x)) if isinstance(x,bool) else str(x) for x in y] for y in db.execute(s).fetchall()]
        except Exception as e: w='ERR '+str(e)[:150]
        if isinstance(w,str): err+=1; continue
        if isinstance(g,str) and 'not supported' in g: ref+=1; print('REF',g[:120],'\n   ',s) if ref<6 else 0; continue
        if isinstance(g,str) or sorted(g)!=sorted(w): bad+=1; print('DIFF',s,'\n   ',g if isinstance(g,str) else sorted(g),'\n   ',sorted(w)) if bad<9 else 0
print(N,'queries',bad,'different',ref,'refused',err,'DuckDB errors')
sys.exit(bool(bad))
