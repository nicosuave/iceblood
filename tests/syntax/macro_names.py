# macro_names.py BIN SEED N: random macros whose parameters, lambdas, subqueries and callers share four names. Each call against the value that
# lexical scoping gives, worked out here, because DuckDB 2.0.1 itself mixes up names where such calls are nested.
import json,random,re,subprocess,sys
import concurrent.futures as F
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3])
NAMES='xyab'
class Macro:
    def __init__(m,name,ps,x): m.name,m.ps,(m.sql,m.fn,m.lam,m.sub)=name,ps,x
def expr(R,free,macros,d,sub=True,own=()):
    """An INTEGER expression over the names `free`: its SQL, what it is worth given their values, and whether it has lambdas and subqueries.
    A subquery has no column called like one of `own`, the parameters around it, which DuckDB refuses."""
    k=R.random()
    if d<=0 or k<.2:
        if free and R.random()<.85: n=R.choice(free); return n,lambda v:v[n],False,False
        c=R.randrange(1,9); return str(c),lambda v:c,False,False
    e=lambda more=(),s=sub: expr(R,sorted(set(free)|set(more)),macros,d-1,s,own)
    def lam(xs,sql,fn): return sql,fn,True,any(x[3] for x in xs)
    if k<.4 or k>=.8 and not macros:
        a,b,o=e(),e(),R.choice('+-*')
        return f"({a[0]} {o} {b[0]})",(lambda v:a[1](v)+b[1](v)) if o=='+' else (lambda v:a[1](v)-b[1](v)) if o=='-' else (lambda v:a[1](v)*b[1](v)),a[2] or b[2],a[3] or b[3]
    if k<.55:
        n=R.choice(NAMES); a,b,c=e(),e(),e(n,False)
        return lam([a,b],f"list_sum(list_transform([{a[0]}, {b[0]}], lambda {n}: {c[0]}))::int",lambda v:sum(c[1]({**v,n:x}) for x in (a[1](v),b[1](v))))
    if k<.6:
        n=R.choice(NAMES); a,b,c=e(),e(),e(n,False)
        return lam([a,b],f"len(list_filter([{a[0]}, {b[0]}], lambda {n}: {n} > {c[0]}))::int",lambda v:sum(x>c[1]({**v,n:x}) for x in (a[1](v),b[1](v))))
    if k<.65:
        n,o=R.sample(NAMES,2); a,b,c=e(),e(),e((n,o),False)
        return lam([a,b],f"list_reduce([{a[0]}, {b[0]}], lambda {n}, {o}: {c[0]})",lambda v:c[1]({**v,n:a[1](v),o:b[1](v)}))
    if k<.7:
        n=R.choice(NAMES); a,c=e(),e(n,False)
        return lam([a],f"list_sum([{c[0]} for {n} in [{a[0]}, 2]])::int",lambda v:sum(c[1]({**v,n:x}) for x in (a[1](v),2)))
    if k<.8:
        left=[n for n in NAMES if n not in own]
        if not sub or not left: return e()
        n=R.choice(left); a,c=R.randrange(1,9),e(n)
        return f"(select {c[0]} from (values ({a})) s({n}))",lambda v:c[1]({**v,n:a}),c[2],True
    m=R.choice(macros)
    if m.sub and not sub: return e()
    xs=[e((),sub and not m.lam) for _ in m.ps]; a=[x[0] for x in xs]
    if len(a)>1 and R.random()<.3: a=a[:1]+[f"{p} := {x}" for p,x in zip(m.ps[1:],a[1:])]
    return f"{R.choice(['','','main.'])}{m.name}({', '.join(a)})",lambda v:m.fn({p:x[1](v) for p,x in zip(m.ps,xs)}),m.lam or any(x[2] for x in xs),m.sub or any(x[3] for x in xs)
def one(seed):
    R=random.Random(seed); macros=[]; made=[]; asked=[]; bad=[]; large=0
    for i in range(R.randrange(1,4)):
        ps=R.sample(NAMES,R.randrange(1,4)); m=Macro(f'm{i}',ps,expr(R,ps,macros,3,own=ps))
        made.append(f"create macro {m.name}({', '.join(ps)}) as {m.sql}"); macros.append(m)
    ps=R.sample(NAMES,2); n=R.choice(NAMES); t=expr(R,sorted({n,*ps}-({n}&set(ps))),macros,2,own=ps) if n not in ps else None
    if t: made.append(f"create macro t0({', '.join(ps)}) as table select {t[0]} as k from (values (4), (5)) s({n})")
    for _ in range(8):
        cols=R.sample(NAMES,2)
        if t and R.random()<.2:
            a=[R.randrange(9),R.randrange(9)]; q=f"select k from t0({a[0]}, {a[1]})"; want=[t[1]({**dict(zip(ps,a)),n:x}) for x in (4,5)]
        else:
            while True:
                x=expr(R,cols,macros,3)
                if re.search(r'm\d\(',x[0]): break
            q=f"select {x[0]} as k from (values (1, 10), (2, 20)) t({', '.join(cols)})"; want=[x[1](dict(zip(cols,r))) for r in ((1,10),(2,20))]
        asked.append((f"select list(k order by k)::text as k from ({q})",str(sorted(want))))
    def run(cs): return subprocess.run([B,'--no-init','--mode','jsonlines',';\n'.join(made+cs)],capture_output=True,text=True,encoding='utf-8')
    def said(p): return [json.loads(l)['k'] for l in p.stdout.splitlines() if l.startswith('{"k"')]
    p=run([q for q,_ in asked]); got=said(p)
    if p.returncode!=0:
        got=[]
        for q,_ in asked:
            p=run([q]); got.append(said(p)[0] if p.returncode==0 else 'refused: '+p.stderr.strip()[-200:])
    for (q,w),g in zip(asked,got):
        if 'out of range' in g or 'overflow' in g.lower() or 'query is too large' in g: large+=1
        elif g!=w: bad.append((made,q,w,g))
    return len(asked),large,bad
sys.set_int_max_str_digits(0)
n=large=wrong=0
with F.ThreadPoolExecutor(4) as ex:
    for k,l,bad in ex.map(one,range(SEED*100000,SEED*100000+N)):
        n+=k; large+=l; wrong+=len(bad)
        for made,q,w,g in sorted(bad,key=lambda b:sum(map(len,b[0]))+len(b[1]))[:1]:
            if wrong<12: print('BAD want',w,'got',g); print('  '+';\n  '.join(made+[q]))
print(f'macro_names {n} bad {wrong}, {large} too large'); sys.exit(wrong>0)
