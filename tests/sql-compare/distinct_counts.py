# distinct_counts.py BIN SEED N: several distinct counts in one GROUP BY over uneven UNION ALL inputs, with 2, 4 and 16 workers, against DuckDB.
import sys,random,subprocess,duckdb,concurrent.futures as cf
B,S,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3])
def make(r):
    k=r.randint(2,4); parts=[]
    lows=[r.choice([1,3,10,60,200,1000,5000]) for _ in range(k)]
    offs=[r.choice([0,0,-5,100,10**6]) for _ in range(k)]
    hot=r.randrange(k); lows[hot]=r.choice([10**9,20000,3000])
    groups=r.choice([1,1,2,5,40,1000])
    for _ in range(r.randint(2,6)):
        n=r.choice([1,1,2,7,40,300,2048,30000,65536,65537,131072,200000])
        cs=[f"(({off}) + (i*{r.choice([1,7,31])}+{r.choice([0,0,1,3,99])}) % {m})::bigint c{j}" for j,(m,off) in enumerate(zip(lows,offs))]
        parts.append(f"select i%{groups} g, {', '.join(cs)} from range({n}) t(i)")
    ty=r.choice(["","","::varchar","::integer"])
    ag=', '.join(f"count(distinct c{j}{ty if j!=hot else ''}) d{j}" for j in range(k))
    if r.random()<.3: ag+=", count(*) n"
    gb=r.random()<.75
    return f"select {'g, ' if gb else ''}{ag} from ({' union all '.join(parts)}) {'group by g order by g' if gb else ''}"
def one(s):
    q=make(random.Random(s)); want=[','.join(map(str,x)) for x in duckdb.connect(config={'threads':1}).execute(q).fetchall()]
    for th in (2,4,16):
        p=subprocess.run([B,'--workers',str(th),q],capture_output=True,text=True,timeout=60)
        got=[l for l in p.stdout.split('\n')[1:] if l and not l.startswith('time_us')]
        if got!=want: return s,th,q,got[:3] or p.stderr[:200],want[:3]
bad=0
with cf.ThreadPoolExecutor(3) as ex:
    for x in ex.map(one,range(S,S+N)):
        if x: bad+=1; bad<4 and print(*x,sep='\n  ')
print("bad",bad,"of",N)
sys.exit(bool(bad))
