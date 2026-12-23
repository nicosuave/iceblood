# Full joins, and top-N lists whose first key is text. BIN SEED N
from place import TESTS
import sys,random,subprocess,duckdb,csv,io,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
T=['t1','t2','t3','t4','t5']
for t in T: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
def side(a):
    t=R.choice(['t3','t5','t3','t1','t2','t4'])
    p=R.random()
    if p<.45:
        key=R.choice(['k','id','g'])
        return f"(select {key} as j, min(s) as s, count(*) as n, sum(m) as m from {t} {R.choice(['','where g<2','where s>=\'a\''])} group by {key}) {a}"
    if p<.7: return f"(select k as j, s, id as n, m from {t} {R.choice(['','where g<2','where id%3=1'])}) {a}"
    if p<.85: return f"(select id as j, s, k as n, m from {t}) {a}"
    return f"(select id as n, id as j, s, m from {t} where {R.choice(['id<0','k is not null','g=1'])}) {a}"
def full():
    on='a.j=b.j'+R.choice(['','',' and a.s=b.s',' and a.n=b.n',' and a.n<b.n',' and a.n>2',' and b.m>10'])
    f=f"{side('a')} full join {side('b')} on {on}"
    p=R.random()
    w=R.choice(['','',' where a.j is null',' where b.j is null',' where a.n>3 or b.n>3',' where coalesce(a.s,b.s) is not null'])
    if p<.35: return f"select count(*), count(a.j), count(b.j), sum(case when a.j is not null and b.j is null then 1 else 0 end), sum(a.n), sum(b.m), min(a.s), max(b.s) from {f}{w}"
    if p<.6: return f"select coalesce(a.s,b.s), count(*), sum(a.n), count(b.j) from {f}{w} group by 1"
    if p<.75: return f"select count(*), sum(z.n), sum(c.id) from (select coalesce(a.j,b.j) as j, a.n as n from {f}{w}) z {R.choice(['join','left join','full join'])} {R.choice(T)} c on z.j=c.id"
    if p<.87:
        # Two joins to one table, side by side.
        return f"with b as {side('')}, u as (select a.j as x, b.j as y, b.s as s from {side('a')} full join b on a.j=b.j union all select b.j, a.j, a.s from {side('a')} full join b on a.j=b.j) select x, count(*), count(y), min(s) from u group by x"
    return f"select a.j,b.j,a.s,b.s,a.n,b.m from {f}{w}"
def top():
    x=R.choice(['s',"s||cast(k as varchar)","s||cast(id as varchar)","cast(id as varchar)","substring(s||cast(id*7919%10007 as varchar),2,5)","upper(s)"])
    src=R.choice(['t3','t5','t3','t1','t2','(select * from t3 union all select * from t5) u','(select a.* from t3 a join t5 b on a.k=b.k) u'])
    d=lambda:R.choice(['',' desc'])+R.choice([' nulls first',' nulls last',''])
    k=[f'1{d()}']+([f'2{d()}'] if R.random()<.6 else [])+([f'3{d()}'] if R.random()<.4 else [])
    if R.random()<.25: k=[k[-1]]+k[:-1] if len(k)>1 else k
    n=[x]+['g','id']
    q=f"select {', '.join(n)} from {src} {R.choice(['','where g<3','where s is not null'])}"
    lim=f" limit {R.choice([1,3,10,100,700,5000])}{R.choice(['','',' offset 5',' offset 200'])}"
    # Compare only what the order settles.
    used=sorted({int(y.split()[0]) for y in k})
    return f"select {', '.join('c%d'%u for u in used)} from ({q} order by {', '.join(k)}{lim}) z(c1,c2,c3)"
def norm(v):
    if v is None or v=='NULL': return 'NULL'
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v)
ok=bad=err=0
for i in range(N):
    q=R.choice([full,top])()
    try: want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: err+=1; continue
    if len(want)>150000: continue
    r=subprocess.run([B,*os.environ.get('OPTS','').split(),'--warehouse',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    got=sorted([norm(v) for v in (x or [''])] for x in [x for x in csv.reader(io.StringIO(r.stdout))][1:])
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-900:-300],[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'duckdb refused',err)
sys.exit(bool(bad))
