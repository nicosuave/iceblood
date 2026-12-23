from place import TESTS
import random,subprocess,sys,duckdb
from concurrent.futures import ThreadPoolExecutor
B=sys.argv[1]; R=random.Random(int(sys.argv[2])); N=int(sys.argv[3]); A=['a','b','c','m','z','é','Ü','日',' ','x'*20,'_','%']
con=duckdb.connect(); con.execute("set threads=1")
for t in ('u1','u2','u3','u4'): con.execute(f"create table {t} as from '{TESTS}/tx/lake/{t}.parquet'")
def lit(k=3): return "'"+''.join(R.choice(A[:-2]) for _ in range(R.randrange(0,k+1)))+"'"
def atom(c):
    k=R.randrange(9)
    if k<3: return f"{c} like '"+''.join(R.choice(A[:-2]+['%','_']) for _ in range(R.randrange(0,3)))+R.choice(["%","","_"])+"'"
    if k==3: return f"{c} {R.choice(['<','<=','>','>='])} {lit()}"
    if k==4: return f"{c} between {lit()} and {lit()}"
    if k==5: return f"substring({c},1,{R.randrange(1,4)}) in ({lit()},{lit()})"
    if k==6: return f"starts_with({c},{lit()})"
    if k==7: return f"{c} {R.choice(['=','<>'])} {lit()}"
    return f"{c} like '{R.choice(A)}!%{R.choice(['','%'])}' escape '!'"
def cond(d=2):
    r=R.random()
    if d==0 or r<.4: return atom(R.choice('sssst'))
    if r<.7: return f"({cond(d-1)} and {cond(d-1)})"
    if r<.93: return f"({cond(d-1)} or {cond(d-1)})"
    return f"not ({cond(d-1)})"
def q():
    t=R.choice(['u4','u4','u4','u1']); k=R.randrange(5)
    if k<2: return f"select count(*), count(s), sum(id), min(t) from {t} where {cond()}"
    if k==2: return f"select count(*), count(s), sum(id), min(t) from (select * from {t} where {cond()} order by {R.choice(['id','id desc'])} limit {R.randrange(1,60)}) z"
    if k==3: return f"select count(*), count(a.s), sum(b.id), min(a.t) from (select * from {t} where {cond()}) a join (select * from u4 where {cond()}) b on a.id=b.id"
    return f"select count(*), count(s), sum(id), min(t) from (select * from {t} where {cond()} union all select * from u4 where s < {lit(1)}) z where id in (select id from u4 where {cond()})"
qs=[q() for _ in range(N)]
def ours(q):
    p=subprocess.run([B,'--warehouse',f'{TESTS}/tx/lake','--stats',q],capture_output=True,text=True,timeout=30); return p.stdout.rstrip('\n').split('\n')[1:],p.stderr
bad=0;skipped=0
with ThreadPoolExecutor(3) as ex:
    for q,(o,e) in zip(qs,ex.map(ours,qs)):
        d=con.execute(q).fetchall()[0]; import csv
        o=next(csv.reader(o),[])
        f=[None if x in('','NULL') else x for x in o[:3]]+[x if d[3] is not None else None for x in o[3:]]
        if f!=[None if v is None else str(v) for v in d[:3]]+[d[3]]:
            bad+=1
            if bad<5: print('BAD',q,d,o,e[:300])
        skipped+= 'pruned' in e
print('queries',N,'bad',bad)
sys.exit(bool(bad))
