from place import TESTS
import random,sys,subprocess,csv,io,duckdb,collections
from concurrent.futures import ThreadPoolExecutor
BIN,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3])
con=duckdb.connect(); con.execute("set threads=2"); con.execute("set memory_limit='2GB'"); con.execute(f"set temp_directory='{TESTS}/ddbtmp'")
for t in ('t1','t2','t3','t4','t5'): con.execute(f"create table {t} as select * from '{TESTS}/fuzz/lake/{t}.parquet'")
C=dict(int=['id','k','g'],date=['d'],ts=['ts'],dec=['m'],dbl=['x'],text=['s'],bool=['b'])
class G:
    def __init__(s,r): s.r=r; s.n=0
    def c(s,*a): return s.r.choice(a)
    def col(s,t,sc):
        o=[f'{a}.{n}' for a,cs in sc for n,ty in cs if ty==t]
        return s.r.choice(o) if o else None
    def const(s,t):
        r=s.r
        return {'int':lambda:str(r.choice([0,1,2,3,5,7,10,-1,100])),'date':lambda:f"date '{r.choice(['2023-12-01','2024-01-15','2024-02-29','2023-11-05','2024-06-30'])}'",'ts':lambda:f"timestamp '{r.choice(['2024-01-01 00:00:00','2024-01-03 12:30:00','2024-02-01 05:00:00'])}'",'dec':lambda:r.choice(['0.5','12.25','-3.10','40.00']),'dbl':lambda:r.choice(['1.5e0','-2.25e0','0e0','4e0']),'text':lambda:r.choice(["'a'","'ab'","'abc'","''","'zed'","'B'"]),'bool':lambda:r.choice(['true','false'])}[t]()
    def e(s,t,sc,d=2):
        r=s.r
        if d<=0 or r.random()<.35:
            c=s.col(t,sc) if r.random()<.85 else None
            return c or (s.const(t) if r.random()<.95 else 'null')
        k=r.randrange(10); E=lambda t2:s.e(t2,sc,d-1)
        if k==0: return f"case when {s.p(sc,d-1)} then {E(t)} else {E(t)} end"
        if k==1: return f"coalesce({E(t)}, {s.const(t)})"
        if t=='int':
            return s.c(lambda:f"({E('int')} + {E('int')})",lambda:f"({E('int')} - {E('int')})",lambda:f"({E('int')} * {s.c('2','-1','3')})",lambda:f"({E('int')} % {s.c('2','3','7')})",lambda:f"({E('int')} // {s.c('2','3','-2')})",lambda:f"{s.c('year','month','day','quarter')}({E(s.c('date','ts'))})",lambda:f"length({E('text')})",lambda:f"abs({E('int')})",lambda:f"({E('date')} - {E('date')})",lambda:f"-({E('int')})",lambda:f"cast({E('dec')} as bigint)")()
        if t=='date': return s.c(lambda:f"cast({E('ts')} as date)",lambda:f"({E('date')} + {s.c('1','-3','30')})",lambda:f"cast(date_trunc('{s.c('month','year','week','quarter')}', {s.col('date',sc) or s.const('date')}) as date)")()
        if t=='ts': return s.c(lambda:f"cast({E('date')} as timestamp)",lambda:f"({E('ts')} + interval {s.c('1 month','3 day','2 hour','1 year')})",lambda:f"({E('date')} - interval {s.c('1 month','3 day')})")()
        if t=='dec': return s.c(lambda:f"({E('dec')} + {E('dec')})",lambda:f"({E('dec')} * {s.c('2','0.5')})",lambda:f"({E('dec')} - {E('int')})",lambda:f"abs({E('dec')})",lambda:f"round({E('dec')}, 1)")()
        if t=='dbl': return s.c(lambda:f"({E('dbl')} + {E('dbl')})",lambda:f"({E('int')} / {s.c('2','4','5')})",lambda:f"({E('dec')} / {s.c('2','8')})",lambda:f"cast({E('int')} as double)",lambda:f"({E('dbl')} * 0.5e0)",lambda:f"floor({E('dbl')})")()
        if t=='text': return s.c(lambda:f"upper({E('text')})",lambda:f"({E('text')} || {E('text')})",lambda:f"substring({E('text')}, {s.c('1','2')}, {s.c('1','2')})",lambda:f"trim({E('text')})",lambda:f"cast({E('int')} as varchar)",lambda:f"replace({E('text')}, 'b', 'xy')")()
        return s.p(sc,d-1)
    def p(s,sc,d=2,sub=False):
        r=s.r; k=r.randrange(15 if sub else 12)
        if d>0 and k==0: return f"({s.p(sc,d-1,sub)} and {s.p(sc,d-1,sub)})"
        if d>0 and k==1: return f"({s.p(sc,d-1,sub)} or {s.p(sc,d-1,sub)})"
        if d>0 and k==2: return f"not ({s.p(sc,d-1,sub)})"
        t=r.choice(['int','int','date','ts','dec','dbl','text'])
        if k==3: return f"{s.e(t,sc,d-1)} is {s.c('','not ')}null"
        if k==4: return f"{s.e(t,sc,d-1)} {s.c('','not ')}in ({', '.join(s.const(t) for _ in range(r.randrange(1,4)))})"
        if k==5: return f"{s.e(t,sc,d-1)} {s.c('','not ')}between {s.const(t)} and {s.const(t)}"
        if k==6: return f"{s.e('text',sc,d-1)} {s.c('like','not like')} '{s.c('a%','%b%','_b%','%','%c','a_c')}'"
        if k==7: return s.col('bool',sc) or 'true'
        if k==12:
            return f"{s.c('','not ')}exists (select 1 from {s.sub(sc,1)})"
        if k==13:
            a=s.alias(); t2=s.c('t1','t2','t3','t5'); return f"{s.e(t,sc,0)} {s.c('','not ')}in (select {a}.{r.choice(C[t])} from {t2} {a}{s.cor(a,sc)})"
        if k==14:
            a=s.alias(); t2=s.c('t1','t2','t3','t5'); return f"{s.e('int',sc,1)} {s.c('<','=','>')} (select {s.c('max','min','count','sum')}({a}.{s.c('k','g','id')}) from {t2} {a}{s.cor(a,sc)})"
        return f"{s.e(t,sc,d-1)} {s.c('=','<>','<','<=','>','>=','=')} {s.e(t,sc,d-1)}"
    def alias(s): s.n+=1; return f'q{s.n}'
    def base(s,a): return (a,[(n,t) for t,ns in C.items() for n in ns])
    def cor(s,a,sc):
        r=s.r
        if r.random()<.35: return ''
        k=s.c('k','g','id'); o=s.col('int',sc)
        w=f" where {a}.{k} = {o}" if o else ' where true'
        if r.random()<.5: w+=f" and {s.p([s.base(a)],1)}"
        return w
    def sub(s,sc,d):
        a=s.alias(); return f"{s.c('t1','t2','t3','t4','t5')} {a}{s.cor(a,sc)}"
    def frm(s,d,big=True):
        r=s.r; n=r.choice([1,1,2,2,3]); sc=[]; out=''
        for i in range(n):
            a=s.alias()
            if d>0 and r.random()<.3:
                q,cols=s.sel(d-1,agg=r.random()<.5); src=f"({q}) {a}"; me=(a,cols)
            else:
                src=f"{r.choice(['t1','t2','t2','t1','t4' if r.random()<.2 else 't3','t5'])} {a}"; me=s.base(a)
            if i==0: out=src; sc=[me]; continue
            j=s.c('join','join','left join','left join','right join','full join')
            t=r.choice(['int','int','int','date','text']); x=s.col(t,sc); y=s.col(t,[me])
            if not x or not y: t='int'; x=s.col(t,sc); y=s.col(t,[me])
            if not x or not y: 
                if r.random()<.5: out+=f' {j} {src} on true'; sc=sc+[me]; continue
                x=y='1'
            on=f"{x} = {y}"
            if r.random()<.35 and j!='full join': on+=f" and {s.p(sc+[me],1)}"
            elif r.random()<.12 and j!='full join': on=f"{x} {s.c('<','>=')} {y} and {x} > {s.const(t)}"
            out+=f" {j} {src} on {on}"; sc=sc+[me]
        return out,sc
    def sel(s,d,agg=None,top=False):
        r=s.r; f,sc=s.frm(d)
        w=f" where {s.p(sc,2,sub=True)}" if r.random()<.65 else ''
        if agg is None: agg=r.random()<.55
        T=['int','int','date','ts','dec','dbl','text','bool']; cols=[]; its=[]
        if agg:
            ks=[]
            for i in range(r.choice([0,0,1,1,2])):
                t=r.choice(T); e=s.e(t,sc,1); ks.append(e); its.append(f'{e} as c{i}'); cols.append((f'c{i}',t))
            for i in range(r.randrange(1,4)):
                t=r.choice(['int','int','dec','date','text','dbl']); e=s.e(t,sc,1); n=f'a{i}'
                k=r.randrange(8); fl=f" filter (where {s.p(sc,1)})" if r.random()<.15 else ''
                if k<2: its.append(f'count(*){fl} as {n}'); cols.append((n,'int'))
                elif k==2: its.append(f"count({s.c('','distinct ')}{e}){fl} as {n}"); cols.append((n,'int'))
                elif k in(3,4): its.append(f"{s.c('min','max')}({e}){fl} as {n}"); cols.append((n,t))
                elif k==5 and t in('int','dec'): its.append(f"avg({e}){fl} as {n}"); cols.append((n,'dbl'))
                else:
                    if t not in('int','dec'): t='int'; e=s.e(t,sc,1)
                    its.append(f"sum({s.c('','','distinct ')}{e}){fl} as {n}"); cols.append((n,t))
            q=f"select {', '.join(its)} from {f}{w}"
            if ks: q+=' group by '+(', '.join(ks) if r.random()<.85 else f"rollup({', '.join(ks)})")
            if r.random()<.2: q+=f" having count(*) {s.c('>','<=')} {s.c('1','2','5')}"
        else:
            for i in range(r.randrange(1,4)):
                t=r.choice(T)
                if r.random()<.12:
                    o=', '.join(x for x in [s.col('int',sc)] if x) or '1'; pb=s.col(r.choice(['int','text']),sc)
                    ints=s.col('int',sc) or '1'
                    wf=s.c(f'rank() over ({"partition by "+pb if pb else ""} order by {o})',f'count(*) over (partition by {pb or 1})',f'sum({ints}) over ({"partition by "+pb if pb else ""} order by {o} range between unbounded preceding and current row)',f'max({ints}) over (partition by {pb or 1})',f'dense_rank() over (order by {o} desc)')
                    its.append(f'{wf} as c{i}'); cols.append((f'c{i}','int'))
                else: its.append(f'{s.e(t,sc,2)} as c{i}'); cols.append((f'c{i}',t))
            q=f"select {s.c('','','','distinct ')}{', '.join(its)} from {f}{w}"
        if (top and r.random()<.3) or (not top and r.random()<.12):
            q=f"select * from ({q}) z order by {', '.join(str(i+1)+s.c('',' desc')+s.c('',' nulls first') for i in range(len(cols)))} limit {s.c('1','3','10')}{s.c('',' offset 2')}"
            if not top: q=f"select * from ({q}) y"
        return q,cols
    def top(s):
        r=s.r; k=r.random()
        if k<.12:
            q,c=s.sel(1); q2=q
            sc=[('u',c),('v',c)]; t=s.col('int',sc[:1]); y=s.col('int',sc[1:])
            j=f"u.{c[0][0]} = v.{c[0][0]}"
            return f"with w as ({q}) select count(*), count(u.{c[0][0]}), {s.e('int',sc,1).replace('null','0')} is null from w u {s.c('join','left join')} w v on {j} where {s.p(sc[:1],1)} group by 3"
        if k<.2:
            x,sc=s.frm(0); y,sc2=s.frm(0); ts=[r.choice(['int','date','text','dec']) for _ in range(2)]
            return f"select {s.e(ts[0],sc)}, {s.e(ts[1],sc)} from {x} {s.c('union','union all','intersect','except')} select {s.e(ts[0],sc2)}, {s.e(ts[1],sc2)} from {y}"
        return s.sel(r.choice([0,1,1,2]),top=True)[0]
def txt(v): return 'NULL' if v is None else 'true' if v is True else 'false' if v is False else str(v)
def norm(v):
    try:
        f=float(v); return ('n',float(f'{f:.9g}')+0.0) if f==f and abs(f)!=float('inf') else ('t',str(f))
    except ValueError: 
        if len(v)>19 and v[4:5]=='-' and v[10]==' ': v=v.rstrip('0').rstrip('.') if '.' in v else v
        return ('t',v)
def ours(q):
    try: p=subprocess.run([BIN,'--folder',f'{TESTS}/fuzz/lake',*__import__('os').environ.get('OPTS','').split(),q],capture_output=True,text=True,timeout=12)
    except subprocess.TimeoutExpired: return 'TIMEOUT',None
    if p.returncode: return 'ERR '+p.stderr.strip()[-200:],None
    return 'ok',[r or [''] for r in csv.reader(io.StringIO(p.stdout))][1:]
def one(i):
    q=G(random.Random(seed*1000003+i)).top()
    cur=con.cursor()
    import threading; tm=threading.Timer(30,cur.interrupt); tm.start()
    try: exp=[[txt(v) for v in r] for r in cur.execute(q).fetchmany(400000)]; ex=None
    except Exception as e: exp=None; ex=str(e)[:160]
    tm.cancel()
    if exp is not None and len(exp)>=300000: return i,q,'big',''
    st,got=ours(q)
    # The timer stopped DuckDB, which says nothing about the query.
    if ex and ex.startswith('INTERRUPT'): return i,q,'duck slow',''
    if exp is None: return i,q,'duckerr' if st!='ok' else 'only duck errs',ex
    if st!='ok': return i,q,('unsupported' if 'not supported' in st else st[:60] if 'TIMEOUT' in st else 'ERR'),st
    k=lambda rs:collections.Counter(tuple(norm(v) for v in r) for r in rs)
    a,b=k(exp),k(got)
    if a==b: return i,q,'same',''
    return i,q,'DIFF',f'duck only {list((a-b).items())[:3]} ours only {list((b-a).items())[:3]} n={len(exp)}/{len(got)}'
if __name__=='__main__':
    cnt=collections.Counter(); out=open(f'{TESTS}/fuzz/out{seed}.txt','w')
    with ThreadPoolExecutor(3) as ex:
        for i,q,st,m in ex.map(one,range(N)):
            cnt[st]+=1
            if st not in('same','duckerr','big','duck slow'): out.write(f'#{i} {st}\n{q}\n{m}\n\n')
    print('differences are in',out.name)
    print(dict(cnt))
    sys.exit(any(cnt[s] for s in cnt if s in('DIFF','ERR','only duck errs')))
