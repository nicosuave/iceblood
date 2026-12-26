"""random ROLLUP/CUBE/GROUPING SETS vs duckdb"""
from place import TESTS,HERE
import sys,random,subprocess,duckdb,csv,io,collections,os
exec(open(HERE+'/sets.py').read().split("def side")[0].split('"""',2)[2])
def nm(v):
    if v is None: return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return float(f'{float(v):.9g}')+0.0
    except Exception:
        s=str(v); return s.rstrip('0').rstrip('.') if len(s)>19 and s[4]=='-' and '.' in s else s
n=collections.Counter()
for i in range(N):
    t=R.choice(T); m=R.choice([1,2,2,3,3,4,5]); big=R.random()<.5
    allk=[f'{a}.{x}' for a in (['q','j'] if big else ['q']) for v in C.values() for x in v]+['q.id % 7','q.k + 1']
    ks=R.sample(allk,m)
    f=f"{t} q"+(f" {R.choice(['left join','join'])} {R.choice(T[:3])} j on q.k = j.id" if big else '')
    k=R.randrange(4)
    if k<2: g=f"rollup({', '.join(ks)})"
    elif k==2 and m<5: g=f"cube({', '.join(ks)})"
    else:
        ss=[R.sample(ks,R.randrange(m+1)) for _ in range(R.randrange(1,5))]
        used=[x for x in ks if any(x in s for s in ss)]
        g="grouping sets ("+', '.join('('+', '.join(s)+')' for s in ss)+")"; ks=used
    ag=R.sample(['count(*)','sum(q.k)','sum(q.m)','min(q.s)','max(q.s)','avg(q.k)','max(q.ts)','min(q.x)','count(q.s)','sum(q.x)','sum(distinct q.g)','count(distinct q.s)','count(*) filter (where q.g = 1)','stddev_samp(q.k)'],R.randrange(1,4))
    if R.random()<.6: ag=[a for a in ag if 'distinct' not in a] or ['count(*)']
    gr=[f"grouping({x})" for x in ks if R.random()<.4]
    w=R.choice(['','',' where q.g > 1',' where q.id < 0'])
    if R.random()<.3:
        # Items that are the same expression are keys of their own when they are named by position.
        ks=[R.choice(ks) if R.random()<.5 else x for x in ks] or [allk[0]]; gr=[]; ag+=R.choice([[],[],['median(q.k)'],['list(q.id order by q.id)::varchar'],["string_agg(q.s, ',' order by q.id)",'median(q.k)']])
        at=[str(i+1) for i in range(len(ks))]+R.choice([[],[],[R.choice(ks)]]); R.shuffle(at)
        g=R.choice([f"rollup({', '.join(at)})",f"cube({', '.join(at[:4])})",f"grouping sets (({', '.join(at)}), {', '.join('('+x+')' for x in at)}, ())"])+(', '+', '.join(at[4:]) if len(at)>4 else '')
    q=f"select {', '.join(ks+ag+gr)} from {f}{w} group by {g}"
    try: e=collections.Counter(tuple(nm(v) for v in r) for r in c.execute(q).fetchall())
    except duckdb.Error as x: n['DuckDB refuses']+=1; continue
    p=subprocess.run([B,'--folder',f'{TESTS}/fuzz/lake',*os.environ.get('OPTS','').split(),q],capture_output=True,text=True,timeout=60)
    if p.returncode: n['err']+=1; print('ERR',q,p.stderr[-200:]); continue
    o=collections.Counter(tuple(nm(v) for v in (r or [''])) for r in list(csv.reader(io.StringIO(p.stdout)))[1:])
    if o==e: n['same']+=1
    else: n['diff']+=1; print('DIFF',q,list((e-o).items())[:2],list((o-e).items())[:2])
print(n)
sys.exit(bool(n['diff']+n['err']))
