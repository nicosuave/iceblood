# Differential test against DuckDB of counts of columns without nulls (engine/full_counts.blood) and of texts that only NOT LIKE and
# contains ask for (Column.dull_without), whose values aren't read. BIN SEED N.
import sys,random,subprocess,duckdb,csv,io,tempfile
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
c.execute('set threads=1')
WORDS=['special','requests','spec','ial','ab','a%b','a_b','','é','naïve','x']
def make(d,t):
    n=C([1,50,3000,9000]); most=C([3,200,100000]); null=lambda e,p: f"case when hash(i,{R.randrange(99)})%{p}=0 then null else {e} end"
    text=' || '.join("["+','.join(f"'{w}'" for w in R.sample(WORDS,4))+f"][1+(hash(i%{most},{k})%4)::int]" for k in range(C([1,2,4])))
    for f in range(C([1,1,3])):
        # Nulls may be in one file only.
        p=C([0,0,0,3]); q=C([0,0,5])
        cols=[f'{null(f"(i*7919)%{C([5,500,9000])}",q) if q else f"(i*7919)%{C([5,500,9000])}"}::int k', f'{null("i",p) if p else "i"}::bigint a', f"{null('i%9',C([2,4])) if C([0,0,1]) else 'i%9'}::int b", f"('t'||i%50) s", f"{null(text,6) if C([0,1]) else text} x"]
        c.execute(f"copy (select {', '.join(cols)} from range({n}) r(i)) to '{d}/{t}_{f}.parquet' (row_group_size {C([2048,100000])}, compression {C(['zstd','snappy','uncompressed'])}, dictionary_size_limit {C([1,100000])}, parquet_version {C(['v1','v2'])})")
def like(a):
    p=C(['%special%requests%','%requests%','%spec%','special%','%ab','%é%','%a!%b%','%a_b%','%ï%','%b%','%requestsspecial%'])
    pos=C(['','not ','not ','not ']); esc=" escape '!'" if '!' in p else ''
    return C([f"{a}.x {pos}like '{p}'{esc}"]*5+[f"not contains({a}.x,'{C(['spec','ab','requests'])}')", f"({a}.x not like '%spec%' or {a}.b=1)", f"({a}.x is null or {a}.x not like '%spec%')", f"({a}.x not like '%spec%' and {a}.x not like '%ab%')", f"({a}.x not like '%spec%' and {a}.x<>'x')", f"({a}.x not like '%spec%' and {a}.x<'n')", f"length({a}.x)>3 and {a}.x not like '%ab%'"])
def gen(d):
    T=[f"read_parquet('{d}/{t}_*.parquet')" for t in 'lr']
    def aggs(ts):
        o=[]
        for _ in range(C([1,2,3])):
            f=C(['count']*5+['sum','max','distinct']); v=f"{C(ts)}.{C(['a','a','k','b','s'])}"
            if f=='sum' and v.endswith('.s'): f='count'
            o.append((f'count(distinct {v})' if f=='distinct' else f'{f}({v})')+C(['','','',f' filter (where {C(ts)}.b>3)']))
        return o
    j=C(['','','left join','left join','left join','inner join','right join','full join'])
    w=lambda t: ' and '.join(R.sample([like(t),f'{t}.b<7',f'{t}.k is not null'],C([1,1,2])))
    if not j:
        key=C(['','l.b','l.k','l.s','l.b, l.s']); src=f"{T[0]} l{C(['',' where '+w('l'),' where '+w('l')])}"; ts=['l']
    else:
        key=C(['','l.k','l.k','l.b','r.b','l.s']); ts=['l','r','r','r']
        src=f"{T[0]} l {j} {T[1]} r on l.k=r.k{C([' and l.k<300',' and l.k<300 and '+w('r'),' and l.k<300 and '+w('r')])}"
        if C([0,0,1]): src+=f" where {w('l')}"
        if C([0,0,1]): src=f"(select * from {T[0]} where k<300) l {j} (select * from {T[1]} r where {w('r')}) r on l.k=r.k"
    a=', '.join(aggs(ts))
    if C([0,0,1]) and key and ',' not in key:
        return f"select n, count(*) from (select {key} g, {aggs(ts)[0]} n from {src} group by 1) z group by 1"
    return f"select {key+', ' if key else ''}{a} from {src}{' group by '+key if key else ''}"
def norm(v):
    if v is None or v=='NULL' or v=='': return ''
    if str(v).lstrip('-').isdigit(): return str(int(v))
    return str(v)
ok=bad=err=rows=0
for i in range(N):
    with tempfile.TemporaryDirectory() as d:
        make(d,'l'); make(d,'r')
        for _ in range(8):
            q=gen(d)
            try: want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
            except duckdb.Error as e: err+=1; print(str(e)[:200]) if err<3 else 0; continue
            rows+=len(want)>1
            r=subprocess.run([B,'--no-init','--workers',C(['1','3']),q],capture_output=True,text=True)
            got=sorted([norm(v) for v in x] or [''] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
            if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-400:],got[:3],want[:3],len(got),len(want),flush=True)
            else: ok+=1
print(seed,'ok',ok,'bad',bad,'duckdb refused',err,'with rows',rows)
sys.exit(bool(bad))
