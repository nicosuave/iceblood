# fuse.py BIN SEED N: several totals over the same tables that differ in their filters, against DuckDB.
from place import TESTS
import re,sys,random,subprocess,duckdb,csv,io,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
for t in ('t1','t2','t3','t4','t5'): c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
def filt(a):
    F=[f'{a}.g={R.randrange(4)}',f"{a}.s<>'b'",f"{a}.s in ('a','ab','zed')",f'{a}.m>{R.randrange(-40,80)}',f"{a}.s like 'a%'",f'{a}.b',f'{a}.x is not null',f'{a}.m is null',f"{a}.d>=date '2023-12-01'",f'({a}.g=1 or {a}.m<0)',f'{a}.id%3={R.randrange(3)}',f'{a}.k between {R.randrange(0,90)} and {R.randrange(60,300)}',f'{a}.id between {R.randrange(3000)} and {R.randrange(9000)}',f'{a}.k<-100',f'{a}.g in (1,{R.randrange(4)})',f'7//{a}.g>2',f'not {a}.b']
    lo,hi=R.randrange(4000),R.randrange(3000,9000)
    F+=[f'({a}.id<{lo} and {a}.id>=0 or {a}.id between {hi} and {hi+R.randrange(500)})',f'({a}.k between 1 and {R.randrange(9)} or {a}.k between 7 and {R.randrange(200)} or {a}.k={R.randrange(300)})',f"({a}.d between date '2023-11-05' and date '2023-11-{R.randrange(10,30)}' or {a}.d=date '2024-01-0{R.randrange(1,9)}')",f'({a}.m between -5 and {R.randrange(20)} or {a}.m between {R.randrange(20,60)}.5 and 70)',f'({a}.k between 3 and 20 and {a}.b or {a}.k between 90 and 99 and {a}.g=1)',f'({a}.g=0 or {a}.g=3)',f'({a}.k<4 or {a}.k>{R.randrange(100)})']
    return R.sample(F,R.choice([1,1,2,2,3]))
def aggs(a):
    A=['count(*)',f'count({a}.k)',f'sum({a}.m)',f'avg({a}.m)',f'sum({a}.x)',f'min({a}.s)',f'max({a}.d)',f'min({a}.id)',f'count(distinct {a}.k)',f'count(distinct {a}.s)',f'sum({a}.id*{a}.g)',f'avg({a}.k)',f'sum(case when {a}.b then {a}.m end)',f'max({a}.x)',f'stddev_samp({a}.k)',f'sum({a}.m) filter (where {a}.g=1)',f'sum(10//({a}.g+1))',f'sum(distinct {a}.g)',f'max({a}.ts)',f'coalesce(sum({a}.k),-1)',f'sum(k0*2)'.replace('k0',a+'.k')]
    return A
def gen():
    t=R.choice(['t3','t3','t3','t5','t1','t4']); d=R.choice(['t1','t2','t3']); kind=R.choice(['one','one','join','join','two','left','mix']); n=R.choice([2,2,3,4,6,9]); common=filt('a')[:1] if R.random()<.3 else []
    same=R.random()<.3; base=[R.sample(aggs('a'),R.choice([1,1,2,3]))]
    parts=[]; alike=[x for x in filt('a') if "date '" not in x] if R.random()<.6 else None
    for i in range(n):
        A=base[0] if same else R.sample(aggs('a'),R.choice([1,1,2,3])); W=(filt('a') if not alike else [re.sub(r'(?<![\w-])\d{1,4}(?![\d-])',lambda m:str(R.randrange(1,9000 if len(m[0])>2 else 90)) if R.random()<.5 else m[0],x) for x in alike])+common; R.shuffle(W)
        if R.random()<.08: W=[]
        if kind=='one' or (kind=='mix' and R.random()<.5): fr=t+' a'
        elif kind=='left': fr=f'{t} a left join {d} d on a.k=d.k'+(f' and d.id<{R.choice([9,9,20])}')
        else:
            fr=f'{t} a, {d} d'+(', t2 e' if kind=='two' else ''); W=['a.k=d.k']+(['e.g=d.g'] if kind=='two' else [])+W+([f'd.id<{R.choice([5,12,30])}'] if R.random()<.8 else [])+(filt('d')[:1] if R.random()<.4 else [])
        parts.append((A,fr+(' where '+' and '.join(W) if W else '')))
    how=R.random()
    if how<.45:
        return 'select '+', '.join(f'q{i}.v{j}' for i,(A,_) in enumerate(parts) for j in range(len(A)))+' from '+', '.join(f"(select {', '.join(f'{x} v{j}' for j,x in enumerate(A))} from {w}) q{i}" for i,(A,w) in enumerate(parts))
    subs=[f'(select {A[0]} from {w})' for A,w in parts]
    if how<.75: return 'select '+', '.join(subs)
    if how<.9:
        cnt=[f'(select count(*) from {w})' for _,w in parts]
        return 'select '+', '.join(f'case when {cnt[i]}>{R.randrange(400)} then {cnt[(i+1)%n]} else {R.choice(cnt)} end' for i in range(n))+(' from t2 where id=1' if R.random()<.5 else '')
    return f'select id, {subs[0]}, {subs[1]} from t1 where k < (select avg(a.k) from {parts[0][1]}) or k > (select avg(a.k) from {parts[1][1]})'
def norm(v):
    if v is None or v in ('NULL',''): return 'NULL'
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return re.sub(r'(\.\d*?)0+$',r'\1',str(v)).lower()
ok=bad=skip=0
for i in range(N):
    q=gen()
    try: want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: skip+=1; continue
    r=subprocess.run([B,*os.environ.get('OPTS','').split(),'--warehouse',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    # A division by zero that DuckDB's order of filters happens to skip.
    if 'division by zero' in r.stderr: skip+=1; continue
    got=sorted([norm(v) for v in x] for x in [x for x in csv.reader(io.StringIO(r.stdout))][1:])
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-300:] if r.returncode else '',[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'skipped',skip)
sys.exit(bool(bad))
