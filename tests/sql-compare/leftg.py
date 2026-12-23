from place import TESTS
import sys,random,subprocess,duckdb,csv,io,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
T=['t1','t2','t3','t4','t5']
for t in T: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
def agg(a,i):
    f=R.choice(['count','sum','min','max','count','avg','count(distinct']); x=R.choice(['id','k','g','m','id+g'] if f in('sum','avg') else ['id','k','g','m','s','d','id+g'])
    x=' + '.join(f'{a}.{y}' for y in x.split('+')); e=f"count(distinct {x})" if '(' in f else f"{f}({x})"
    if R.random()<.12: e+=f" filter (where {a}.g>{R.randrange(3)})"
    if f=='avg': e=f"round({e},4)"
    return e
def gen():
    l,r=R.choice(['t1','t2','t3','t5']),R.choice(T); on=[f'a.{x}=b.{y}' for x,y in [R.choice([('k','k'),('id','k'),('k','id'),('id','id'),('g','g') if 't3' not in (l,r) and 't5' not in (l,r) else ('id','k'),('s','s') if l in('t1','t2') else ('id','k')])]]
    if R.random()<.25: on.append('a.g=b.g')
    if R.random()<.35: on.append(R.choice(["b.s like 'a%'","b.g<>2","b.m>0","a.g>1","b.s not like '%b%'","a.m<b.m"]))
    keys=R.choice([['a.id'],['a.k'],['a.g'],['a.id','a.g'],['a.k','a.s'],[],['b.k'],['a.d']])
    A=[agg(R.choice('bbbbbba'),i) for i in range(R.randrange(1,4))]+(['count(*)'] if R.random()<.3 else [])
    q=f"select {', '.join(keys+A)} from {l} a left join {r} b on {' and '.join(on)}"
    if R.random()<.25: q+=' where '+R.choice(['a.g<3','a.k>5','b.g is null','b.id>10','a.s is not null'])
    if keys: q+=' group by '+', '.join(keys)
    if R.random()<.2: q+=' having '+R.choice(['count(b.id)>1','count(b.id)=0','sum(b.id) is null'])
    if R.random()<.3: q=f"select x0, count(*), sum(x0) from (select {A[0]} from {l} a left join {r} b on {' and '.join(on)} group by {', '.join(keys) or 'a.id'}) z(x0) group by x0" if A[0][:5]=='count' else q
    return q
def norm(v):
    if v is None or v=='NULL': return 'NULL'
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v)
ok=bad=0
for i in range(N):
    q=gen()
    try: want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: continue
    r=subprocess.run([B,*os.environ.get('OPTS','').split(),'--warehouse',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    got=[x for x in csv.reader(io.StringIO(r.stdout))][1:]
    got=sorted([norm(v) for v in x] for x in got)
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-900:-300],[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad)
sys.exit(bool(bad))
