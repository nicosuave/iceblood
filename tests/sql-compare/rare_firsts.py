# Differential test against DuckDB of ORDER BY with a small LIMIT over filters that few rows pass, for which the workers' rows are counted
# together (exec/cutoff.blood) and rows past the bar are left out before their texts are searched (scan/exec.blood). BIN SEED N.
# Rows that tie on all keys may be any of them, so keys are compared in order, and rows only if the last key is unique.
import sys,random,subprocess,duckdb,csv,io,tempfile
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
c.execute("set threads=1; set timezone='UTC'")
KEYS={'t':"timestamp '2020-01-01' + to_seconds((hash(i,{s})%{m})::bigint)",'d':"date '2020-01-01' + (hash(i,{s})%{m})::int",'n':"(hash(i,{s})%{m})::int - 50",'x':"((hash(i,{s})%{m})::bigint - 50)/8.0",'h':"(hash(i,{s})%{m})::hugeint * 10000000000000000000",'s':"'k'||(hash(i,{s})%{m})"}
def make(d,t):
    n=C([300,20000,60000]); rare=C([1,7,60,1000])
    for f in range(C([1,3])):
        cols=[f'i+{f*n} id']
        for k,e in KEYS.items():
            e=e.format(s=R.randrange(99),m=C([3,40,100000])); 
            if C([0,0,1]): e=f'case when hash(i,{R.randrange(99)})%{C([2,9])}=0 then null else {e} end'
            # Keys that rise through the file, as times often do.
            if k in 'tn' and C([0,1]): e={'t':"timestamp '2020-01-01' + to_seconds(i//3)",'n':f'(i+{f*n})//5'}[k]
            cols.append(f'{e} {k}')
        cols.append(f"'http://'||hash(i)||case when hash(i,7)%{max(n//rare,1)}=0 then 'google' else 'other' end||i u"); cols.append(f'(hash(i,3)%{C([4,500])})::int b')
        c.execute(f"copy (select {', '.join(cols)} from range({n}) r(i)) to '{d}/{t}_{f}.parquet' (row_group_size {C([2048,10240,100000])}, compression {C(['zstd','snappy'])}, dictionary_size_limit {C([1,100000])})")
def gen(d):
    T=[f"read_parquet('{d}/{t}_*.parquet')" for t in 'lr']; r=lambda p: C([f"{p}u like '%google%'"]*4+[f"{p}b=1",f"{p}u like '%google%' and {p}b<3",f"{p}u like '%goo%gle%'",f"contains({p}u,'google') and {p}u not like '%77%'","true"])
    keys=R.sample(list(KEYS),C([1,1,1,2])); unique=C([0,1]); lim=C([1,3,10,10,100,1000,1024,2000]); off=C(['','','',f' offset {C([1,20,500])}'])
    form=C(['scan']*5+['union','join','group','left'])
    order=lambda p: ', '.join(f"{p}{k}{C(['',' desc'])}{C([' nulls first',' nulls last'])}" for k in keys+(['id'] if unique else []))
    out=', '.join(keys)+(', id' if unique else '')
    if form=='union': return f"select {out} from (select * from {T[0]} where {r('')} union all select * from {T[1]} where {r('')}) z order by {order('')} limit {lim}{off}"
    if form=='group': return f"select {out} from (select {out}, count(*) n from {T[0]} where {r('')} group by {out}) z order by {order('')} limit {lim}{off}"
    if form in('join','left'):
        o=', '.join('l.'+x for x in out.split(', '))
        return f"select {o} from {T[0]} l {'left ' if form=='left' else ''}join (select b, count(*) m from {T[1]} where {r('')} group by b) r on l.b=r.b where {r('l.')} order by {order('l.')} limit {lim}{off}"
    return f"select {out}{', u' if unique else ''} from {T[0]} where {r('')} order by {order('')} limit {lim}{off}"
def norm(v):
    if v is None or v=='NULL' or v=='': return ''
    v=str(v)
    try: return f'{float(v):.6g}' if '.' in v or 'e' in v else v
    except ValueError: return v
ok=bad=err=rows=0
for i in range(N):
    with tempfile.TemporaryDirectory() as d:
        make(d,'l'); make(d,'r')
        for _ in range(8):
            q=gen(d)
            try: want=[[norm(v) for v in x] for x in c.execute(q).fetchall()]
            except duckdb.Error as e: err+=1; print(str(e)[:200]) if err<3 else 0; continue
            rows+=len(want)>0
            r=subprocess.run([B,'--no-init','--workers',C(['1','3','8']),q],capture_output=True,text=True)
            got=[[norm(v) for v in x] or [''] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]]
            if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-400:],[(g,w) for g,w in zip(got,want) if g!=w][:2],len(got),len(want),flush=True)
            else: ok+=1
print(seed,'ok',ok,'bad',bad,'duckdb refused',err,'with rows',rows)
sys.exit(bool(bad))
