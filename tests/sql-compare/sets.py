"""random INTERSECT, EXCEPT and UNION chains vs duckdb"""
from place import TESTS
import sys,random,subprocess,duckdb,csv,io,collections,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
T=['t1','t2','t3','t4','t5']
for t in T: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
C={'int':['id','k','g'],'date':['d'],'ts':['ts'],'dec':['m'],'dbl':['x'],'text':['s'],'bool':['b']}
def side(ts):
    t=R.choice(T); a=R.choice(['q','j'])
    f=f"{t} q" if a=='q' else f"{t} q left join {R.choice(T[:3])} j on q.k=j.id and j.g<3"
    al=['q'] if a=='q' else ['q','j']
    cs=[f"{R.choice(al)}.{R.choice(C[x])}" for x in ts]
    w=R.choice(['',f' where q.g > {R.randrange(4)}',' where q.s is null',' where q.k is null or q.g=1'])
    e=R.random()
    if e<.25: return f"select {', '.join(cs)} from {f}{w} group by {', '.join(cs)}"
    if e<.4: return f"select {', '.join(f'a{i}' for i in range(len(cs)))} from (select {', '.join(f'{x} a{i}' for i,x in enumerate(cs))}, count(*) n from {f}{w} group by {', '.join(cs)}, q.id % 3) z"
    return f"select {R.choice(['','distinct '])}{', '.join(cs)} from {f}{w}"
n=collections.Counter()
def nm(v):
    if v is None: return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return round(float(v),6)+0.0
    except Exception:
        s=str(v); return s.rstrip('0').rstrip('.') if len(s)>19 and s[4]=='-' and '.' in s else s
for i in range(N):
    ts=[R.choice(list(C)) for _ in range(R.choice([1,1,2,2,3]))]
    q=side(ts)
    for _ in range(R.choice([1,1,2,3])):
        op=R.choice(['intersect','except','union','union','union all','intersect all','except all'])
        q=f"({q}) {op} ({side(ts)})"
    if R.random()<.3: q=f"select count(*), count(c0) from ({q}) u({', '.join(f'c{k}' for k in range(len(ts)))})"
    e=collections.Counter(tuple(nm(v) for v in r) for r in c.execute(q).fetchall())
    p=subprocess.run([B,'--warehouse',f'{TESTS}/fuzz/lake',*os.environ.get('OPTS','').split(),q],capture_output=True,text=True,timeout=60)
    if p.returncode: n['err']+=1; print(q,p.stderr[-200:]); continue
    g=collections.Counter(tuple(nm(v) for v in (r or [''])) for r in list(csv.reader(io.StringIO(p.stdout)))[1:])
    if g==e: n['same']+=1
    else: n['diff']+=1; print('DIFF',q,list((e-g).items())[:2],list((g-e).items())[:2])
print(n)
sys.exit(bool(n['diff']+n['err']))
