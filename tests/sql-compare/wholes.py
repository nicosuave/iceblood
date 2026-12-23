# wholes.py BIN SEED N: totals over whole partitions that repeated rows don't matter for, against DuckDB. Counts how
# many were planned as groupings.
from place import TESTS
import sys,random,subprocess,duckdb,csv,io,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
T=['t1','t2','t3','t5']
for t in T: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
A=['sum(m)','count(*)','avg(m)','min(id)','max(m)','count(x)','max(s)','sum(m) filter (where g>1)','stddev(m)','count(*) filter (where m>0)','min(s)']
F=['g<3',"s<>'b'",'m>0','x is not null','id%3=0','k between 3 and 200','id<0']
def over(p):
    # With the last two a row's total depends on where it stands.
    return R.choice([f'partition by {p}']*4+[f'partition by {p} order by id rows between unbounded preceding and unbounded following',f'partition by {p} order by id',f'partition by {p} order by id rows between 1 preceding and current row'])
def gen():
    ks=R.choice([['k'],['g'],['s'],['k','g'],['g','s'],['k','g','s']]); p=', '.join(R.sample(ks,len(ks)))
    n=R.randint(1,3); same=R.random()<.8
    ws=[f"{R.choice(A)} over ({over(p if same else R.choice(ks))}) v{i}" for i in range(n)]
    fr=R.choice(T); w=R.sample(F,R.choice([0,1,1,2]))
    if R.random()<.25: fr+=' join (select id i2, k k2 from t2 where id<60) on k=k2'
    q=f"select {', '.join(ks)}, id, g+1 g1, {', '.join(ws)} from {fr}"+(' where '+' and '.join(w) if w else '')
    keep=R.sample(ks,R.randint(0,len(ks)))+[f'v{i}' for i in range(n) if R.random()<.8]
    if R.random()<.15: keep.append(R.choice(['id','g1']))
    if R.random()<.2 and 'g' in ks: keep.append('coalesce(g,0)*2 e')
    keep=keep or ['v0']; h=R.choice(['','',' where v0 is not null',' where v0>5' if 'max(s)' not in ws[0] and 'min(s)' not in ws[0] else ''])
    names=[x.split()[-1] for x in keep]
    # The last digit of a deviation may differ from ours, so rows with one can't be counted or intersected.
    way=R.randrange(3 if 'stddev' in q else 5)
    if way==0: return f"select distinct {', '.join(keep)} from ({q}){h}"
    if way==1: return f"select {', '.join(keep)}, max(v0) z from ({q}){h} group by all"
    if way==2: return f"select count(distinct {names[0]}), max({names[-1]}) from (select {', '.join(keep)} from ({q}){h})"
    if way==3: return f"select {', '.join(keep)}, count(*) z from ({q}){h} group by all"
    return f"select {', '.join(keep)} from ({q}){h} intersect select {', '.join(keep)} from ({q})"
def norm(v):
    if v is None or v in ('NULL',''): return 'NULL'
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v).lower()
# A line without text is a null. Doubles that differ in the last digit are two rows for one engine and one for the other.
distinct=lambda rows: sorted(map(list,{tuple(x) for x in rows}))
ok=bad=skip=grouped=0
for i in range(N):
    q=gen()
    try: want=distinct([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: skip+=1; continue
    run=lambda *o: subprocess.run([B,*o,*os.environ.get('OPTS','').split(),'--folder',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    r=run(); grouped+='window' not in run('--explain').stdout
    got=distinct([norm(v) for v in x or ['']] for x in [x for x in csv.reader(io.StringIO(r.stdout))][1:])
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-300:] if r.returncode else '',[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'skipped',skip,'grouped',grouped)
sys.exit(bool(bad))
