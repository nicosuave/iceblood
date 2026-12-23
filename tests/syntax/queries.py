# queries.py BINARY SEED N: random queries in DuckDB's own syntax (DISTINCT ON, COLUMNS, aliases, BY NAME, WINDOW, ANY and ALL, PIVOT and UNPIVOT, LATERAL, LIMIT with a percentage and so on) through iceblood and DuckDB.
import csv,io,os,random,re,subprocess,sys,tempfile,duckdb
from concurrent.futures import ThreadPoolExecutor
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); r=random.Random(SEED)
D=os.path.join(tempfile.gettempdir(),'iceblood-syntax-random'); os.makedirs(D,exist_ok=True)
con=duckdb.connect(); con.execute("set timezone='UTC'")
t=random.Random(1)
def cell(k): return 'null' if t.random()<.15 else str(t.randint(0,k)) if k else "'"+t.choice(['a','b','ab','B','abc','','x_y','aa'])+"'"
MADE={'a':("id,g,h,x,y,s",[[str(i),cell(4),cell(2),cell(9),cell(30),cell(0)] for i in range(40)]),'b':("id,g,z,s",[[str(i*2),cell(4),cell(9),cell(0)] for i in range(25)])}
for n,(names,rows) in MADE.items():
    q=f"create table {n} as select * from (values {','.join('('+','.join(x)+')' for x in rows)}) v({names})"
    con.execute(q.replace('select *','select '+','.join(c if c=='s' else c+'::bigint as '+c for c in names.split(','))))
    if not os.path.exists(f'{D}/{n}/metadata/version-hint.text'): subprocess.run([B,'--folder',D,q],check=True,capture_output=True)
A=['id','g','h','x','y']; one=lambda *x: r.choice(x)
def num(cols=A,deep=2):
    k=r.random()
    if deep==0 or k<.45: return one(*cols)
    if k<.6: return str(r.randint(0,9))
    if k<.7: return f'coalesce({num(cols,deep-1)}, {num(cols,deep-1)})'
    if k<.78: return f'{one(*cols)}.abs()'
    if k<.84: return f'case when {test(cols,deep-1)} then {num(cols,deep-1)} else {num(cols,deep-1)} end'
    return f'({num(cols,deep-1)} {one("+","-","*")} {num(cols,deep-1)})'
def test(cols=A,deep=1):
    k=r.random()
    if k<.12: return f'({num(cols,deep)} {one("=","==","<>","<","<=",">",">=")} {one("any","all","some")} (select {one("z","g","id")} from b{one(""," where z > 5"," where z > 50"," where z is not null"," where b.g = "+cols[0])}))'
    if k<.2: return f'({num(cols,deep)} {one("=","<>","<",">=")} {one("any","all")} ([{", ".join(one("null",*map(str,range(9))) for _ in range(r.randint(1,3)))}]))'
    if k<.3: return f'({num(cols,deep)} {one("in","not in")} [1, 3, {one("null","5","7")}])'
    if k<.42: return f'(({num(cols,deep)}) is {one("","not ")}{one("true","false","unknown","null")})'
    if k<.5 and deep>0: return f'({test(cols,deep-1)} {one("and","or")} not {test(cols,deep-1)})'
    return f'({num(cols,deep)} {one("=","==","<>","<",">=")} {num(cols,deep)})'
def pick():
    return one("*","* exclude (s)","* exclude (id, s)","'x|y'","'^[g-h]$'","['x', 'y']","['id', 'X']","lambda c: c in ['g', 'x']","lambda c: c < 'h'","lambda c: c not like 'i%' and length(c) = 1","a.*")
def columns():
    k=r.random(); p=one("* exclude (s)","'x|y|g'","['x', 'y']","lambda c: c <> 's'","* exclude (id, s)")
    if k<.2: return f"columns({pick()})"
    if k<.35: return f"columns({p}) + {num()}"
    if k<.45: return f"columns({p}) + columns({p})" 
    if k<.55: return f"coalesce(*columns({p})) as c1"
    if k<.65: return f"columns('(x|y)') as 'n_{one(chr(92)+'0',chr(92)+'1')}_z'"
    if k<.75: return f"greatest(*columns({p}), {num()}) as c2"
    if k<.85: return f"[*columns({p})] as c3"
    return one("* like '%'","* like 'x%'","* not like 'i%'","* ilike 'X'","* similar to '[xy]'","* glob '[gh]'","* exclude (id) like '%'")
def chain():
    # Aliases that later items use.
    out=[];cols=list(A)
    for i in range(r.randint(2,4)):
        n=one('v','v','V','vV')+str(i); e=num(cols); out.append(one(f'{e} as {n}',f'{n}: {e}')); cols+=[n,n]
    return out,cols
def windows():
    names={'w1':f"(partition by {one('g','h','g, h')})",'w2':f"(partition by h order by {one('x','y desc')}, id)",'w3':'(w1 order by id)'}
    use=[f"{one('sum','min','max','count','avg')}({num()}) over {one('w1','W2','w3','(w1)','(w1 order by id)','(w2 rows between 1 preceding and 1 following)','(w3 rows 2 preceding)')} as f{i}" for i in range(r.randint(1,3))]
    return f"select id, {', '.join(use)} from a window {', '.join(f'{n} as {w}' for n,w in names.items())}{one('',' qualify row_number() over w3 <= 2')} order by all"
def total():
    f=one('sum','max','min','count','avg','first'); c=one('x','y','id')
    a='count(*)' if r.random()<.15 else f'first({c} order by id)' if f=='first' else f'{f}({c})'
    if r.random()<.15: a+=f' filter ({one("x > 3","s is not null","id < 20")})'
    if r.random()<.15: a=one(f'coalesce({a}, 0)',f'{a} + 1')
    return a
def pivot():
    # With no GROUP BY the rows are those of the columns that nothing reads.
    src=one('a','a','(select g, h, x, y, id from a)','(select g, h, s, x, y, id % 3 as id from a where '+test()+')'); keys=['g','h']+['s']*(src[0]!='(' or 'h, s' in src)
    k=r.sample(keys,r.randint(1,2)); some={'g':['0','1','2','3','null'],'h':['0','1','2'],'s':["'a'","'b'","''","'none'"]}; by=[c for c in keys if c not in k]
    made=[total() for _ in range(r.randint(1,2))]; made=[m+(f' as m{i}' if len(made)>1 or r.random()<.3 else '') for i,m in enumerate(made)]
    group=f' group by {", ".join(by)}' if by and r.random()<.8 else ''
    if r.random()<.4:
        ins=' '.join(f"{c} in ({', '.join(v+one('',f' as {c}{i}') for i,v in enumerate(r.sample(some[c],2)))})" for c in k)
        return f"from {src} pivot ({', '.join(made)} for {ins}{group}) order by all"
    on=[one(c,c,f"{c} in ({', '.join(r.sample(some[c],2))})",f'({c} is null)') if len(k)>1 or r.random()<.7 else one(f'x % {r.choice([3,40])}',f"{c} || '!'",'y') for c in k]
    return f"pivot {src} on {', '.join(on)} using {', '.join(made)}{group} order by all"
def unpivot():
    c=r.sample(['g','h','x','y'],r.randint(1,4)); k=r.randrange(5); src=one('a','(select id, g, h, x, y from a where '+test()+')','(select id, g, h, x, y, x as X from a)')
    if k==0: return f"unpivot {src} on {', '.join(c)}{one('',' into name n value v')} order by all"
    if k==1: return f"unpivot {src} on columns({one(chr(39)+'g|x'+chr(39),'['+', '.join(chr(39)+x+chr(39) for x in c)+']')}){one('',' + 1')} into name n value v order by all"
    if k==2: return f"unpivot {src} on (g, x) as a, ({c[0]}, y){one('',' as b')} into name n values v, w order by all"
    return f"from {src} unpivot {one('','include nulls ','exclude nulls ')}(v for n in ({', '.join(x+one('',' as c'+x) for x in c)})){one('',' as u')} where v > 1 or v is null order by all"
def lateral():
    # Queries in FROM that read the tables before them.
    out=r.choice(A); cond=one(f'b.g = a.{one("g","h")}',f'b.id < a.{out}',f'b.id = a.id',f'b.z > a.{out} and b.g = a.g',f'b.g = a.g + {r.randint(0,2)}')
    k=r.randrange(9); word=one('','lateral ')
    if k==0: q=f"select z, b.id + a.{out} as w from b where {cond}"
    elif k==1: q=f"select {one('count(*)','sum(z)','max(b.id)',f'sum(z + a.{out})','count(z)')} as w from b where {cond}{one('',' having count(*) > 1')}"
    elif k==2: q=f"select b.g as z, {one('count(*)','min(z)')} as w from b where {cond} group by b.g"
    elif k==3: q=f"select z, b.id as w from b where {cond} order by z {one('','desc')} nulls last, b.id limit {r.randint(1,3)}{one('',' offset 1')}"
    elif k==4: q=f"select a.{out} + 1 as w, {test()} as v"
    elif k==5: q=f"select distinct b.g as w from b where {cond}"
    elif k==6: q=f"select * from (values (a.{out}), (a.id), (7)) v(w)"
    elif k==7: q=f"select z, row_number() over (order by z, b.id) as w from b where {cond}"
    else: q=f"select w from (select b.id as w, z from b where {cond}) c where w > {r.randint(0,20)} union all select a.{out}"
    how=one(f'from a, {word}({q}) x',f'from a cross join {word}({q}) x',f'from a join {word}({q}) x on true',f'from a left join {word}({q}) x on true',f'from a left join {word}({q}) x on w > 3',f'from (select * from a where {test()}) a, {word}({q}) x')
    return f"select a.id, x.* {how}{one('',' where w is not null',f' where {test()}')} order by all" if r.random()<.8 else f"select a.g, count(*) as n, sum(w) as s {how} group by a.g order by all"
def cut():
    n=one(f'{r.randint(0,100)}%',f'{r.randint(0,1000)/10} percent',f'(select {one("count(*)","max(z)","min(id)","null")} from b where z > {r.randint(0,9)})',f'({r.randint(1,99)}) %',f'(select {r.randint(1,99)}) %',str(r.randint(0,50)))
    o=one('','',f' offset {r.randint(0,30)}',f' offset (select count(*) from b where z < {r.randint(0,6)})')
    q=f"select {one('id','id, x','g, id','s, id')} from a{one('',' where '+test())} order by {one('x desc','g','s','h desc')} {one('','nulls first')}, id limit {n}{o}"
    return one(q,f"select count(*) as n, sum(id) as s from ({q}) v",f"with v as ({q}) select * from v order by all",f"select id from b where id in (select id from ({q}) v) order by id")
def query():
    k=r.randrange(21)
    if k>18: return cut()
    if k>15: return lateral()
    if k>13: return unpivot()
    if k>11: return pivot()
    if k==0:
        on=one('g','h','g, h','x % 3','1','s','x is null','g + h')
        return f"select distinct on ({on}) {one('g','x','x % 3')} as k, id, {num()} as v from a{one('',' where '+test())} order by {one('g','x desc','k','v nulls first')}, {one('id','id desc')}{one('',' limit 5')}"
    if k==1:
        n=one('g','h'); return f"select distinct on ({n}) {n}, x, count(*) as n, sum(y) from a group by {n}, x order by {n}, {one('n desc, x','sum(y), x','x desc')}"
    if k in (2,3): return f"select {columns()}{one('',', id',f', {columns()}')} from a{one('',' where '+test(),' where columns(['+chr(39)+'g'+chr(39)+', '+chr(39)+'x'+chr(39)+']) > 1')} order by all"
    if k==4: return f"select {one('min','max','count','sum')}(columns({one('* exclude (s)',chr(39)+'x|y'+chr(39))})), count(*) as n from a {one('','group by g')} order by all"
    if k in (5,6):
        
        # An alias that stands for a subquery isn't known inside another subquery yet, so the test has only one kind.
        c,cols=chain(); w=test(cols[5:]+A,0)
        if 'select' in w: w=test(A)
        return f"select {', '.join(c)}{one(',','')} from a{one('',' where '+w)} order by all"
    if k==7:
        return f"select {one('g','h','g % 2')} as k, sum(x) as total, total {one('+','*')} {one('2','count(*)','k')} as more from a group by {one('k','all','1')}{one('',' having total > 9')} order by all"
    if k==8: return windows()
    if k==9:
        side=lambda n: f"select {', '.join(r.sample({'a':A+['s'],'b':['id','g','z','s']}[n],r.randint(1,4)))} from {n}{one('',' where id < 9')}"
        return ' '.join(x for i in range(r.randint(2,3)) for x in ([one('union by name','union all by name')] if i else [])+[side(one('a','b'))])+' order by all'
    if k==10: return f"select id, {test()} as t1, {test()} as t2 from a order by all"
    return f"select id from a where {test()} order by {one('id','columns(['+chr(39)+'g'+chr(39)+', '+chr(39)+'id'+chr(39)+'])','a.id,')}"
def ours(q):
    p=subprocess.run([B,'--folder',D,q],capture_output=True,text=True,timeout=60)
    return p.stderr.strip().split('\n')[0][:200] if p.returncode else [x or [''] for x in csv.reader(io.StringIO(p.stdout))]
def shown(v):
    if v is None: return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    if isinstance(v,list): return '['+', '.join(map(shown,v))+']'
    return str(v)
def same(a,b):
    if a==b: return True
    try: return abs(float(a)-float(b))<=1e-9*max(1,abs(float(b)))
    except ValueError: return False
qs=[query() for _ in range(N)]; bad=fails=more=0
with ThreadPoolExecutor(4) as ex: got=list(ex.map(ours,qs))
for q,o in zip(qs,got):
    try: c=con.execute(q); names=[d[0] for d in c.description]; d=[[shown(v) for v in x] for x in c.fetchall()]
    except Exception as e: d=str(e).split('\n')[0][:200]
    if isinstance(d,str):
        # What DuckDB refuses needn't be refused here.
        fails+=isinstance(o,str); more+=isinstance(o,list); continue
    # Names are compared where both are plain ones: expressions are written out differently.
    if isinstance(o,str): ok=False
    else: ok=len(o)-1==len(d) and all(len(x)==len(y) and all(map(same,x,y)) for x,y in zip(o[1:],d)) and all(x==y for x,y in zip(o[0],names) if re.fullmatch(r'\w+',y))
    if not ok: bad+=1; print(q,'\n  ours',o if isinstance(o,str) else o[:7],'\n  duck',[names]+d[:6])
print('queries',N,'bad',bad,'both fail',fails,'only we take',more); sys.exit(bad>0)
