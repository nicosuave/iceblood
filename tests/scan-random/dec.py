from place import TESTS
import os,shutil,random,subprocess,sys,duckdb,decimal,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
decimal.getcontext().prec=60; D=decimal.Decimal
seed=int(sys.argv[3]); W=f'{TESTS}/dec{seed}'; rnd=random.Random(seed); con=duckdb.connect(); shutil.rmtree(W,ignore_errors=True); os.makedirs(W+'/raw')
c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d')
T=[('a',38,0),('b',38,10),('e',38,20),('f',20,2),('g',19,0),('h',12,2)]
E=[2**63,2**63-1,2**63-2,-2**63,-2**63+1,-2**63-1,2**64,-2**64,0,1,-1,2**64+5]
names=[]
for v in range(4):
    n=20000; cols={'id':pa.array(range(n),pa.int64())}
    mode={t[0]:rnd.choice(['small','small','mix','big','few']) for t in T}
    for (nm,p,s) in T:
        few=[rnd.randrange(-10**(p-3),10**(p-3)) for _ in range(20)]+[x for x in E if abs(x)<10**p]
        def val():
            if rnd.random()<.05: return None
            m=mode[nm]
            if m=='mix': m=rnd.choice(['small','big','edge'])
            if m=='edge': x=rnd.choice(E)
            elif m=='small': x=rnd.randrange(-5000,5000)
            elif m=='few': x=rnd.choice(few)
            else: x=rnd.randrange(-10**(p-3),10**(p-3))
            if abs(x)>=10**p: x=x%1000
            return D(x).scaleb(-s)
        cols[nm]=pa.array([val() for _ in range(n)],pa.decimal128(p,s))
    t=pa.table(cols); nm=f't{v}'; tb=c.create_table('d.'+nm,schema=t.schema); f=f'{W}/raw/{nm}.parquet'
    pq.write_table(t,f,data_page_size=8000,row_group_size=7000,write_page_index=True,use_dictionary=rnd.random()<.6,store_decimal_as_integer=rnd.random()<.5,compression='zstd'); tb.add_files([f])
    m=c.load_table('d.'+nm).metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-14])
    con.execute(f"create view {nm} as select * from read_parquet('{f}')"); names.append(nm)
def lit(p,s):
    x=rnd.choice([rnd.choice(E),rnd.randrange(-5000,5000),rnd.randrange(-10**(p-3),10**(p-3))])
    if abs(x)>=10**p: x%=1000
    return format(D(x).scaleb(-s),'f')
def pred(pre=''):
    nm,p,s=rnd.choice(T); k=rnd.random(); q=pre+nm
    if k<.1: return f'{q} is not null'
    if k<.25: return f"{q} in ({','.join(lit(p,s) for _ in range(4))})"
    if k<.4: a,b=sorted([lit(p,s),lit(p,s)],key=D); return f'{q} between {a} and {b}'
    if k<.5: return f'({q} < {lit(p,s)} or {pre}id < {rnd.randrange(20000)})'
    return f"{q} {rnd.choice(['=','<','>','<=','>=','<>'])} {lit(p,s)}"
bad=err=0; Q=int(sys.argv[2])
for i in range(Q):
    w=' and '.join(pred() for _ in range(rnd.randrange(3))) or '1=1'; nm=rnd.choice(names); x,p,s=rnd.choice(T); y=rnd.choice(T)[0]; k=rnd.randrange(6)
    if k==0: q=f"select count(*),count({x}),min({x}),max({x}),sum({x}),count(distinct {y}) from {nm} where {w}"
    elif k==1: q=f"select {x},{y},id from {nm} where {w} order by {x} {rnd.choice(['','desc'])} nulls last,id limit 15"
    elif k==2: q=f"select {x},count(*),sum(h),max({y}) from {nm} where {w} group by 1 order by 1 nulls last limit 40"
    elif k==3: q=f"select count(*),sum(t.id),min(u.{x}) from {nm} t join {rnd.choice(names)} u on t.{x}=u.{x} where t.id<3000 and {pred('u.')}"
    elif k==4: q=f"select count(*),sum(id) from {nm} where {x} in (select {x} from {rnd.choice(names)} where id<500 and {w})"
    else: q=f"select {x}+{y},{x}-1,-{x},{x}*2,id from {nm} where {w} order by id limit 10"
    a=[sys.argv[1],'--warehouse',W+'/d',q]
    if rnd.random()<.3: a[1:1]=['--memory','1']
    r=subprocess.run(a,env={'PATH':'/usr/bin'},capture_output=True,text=True)
    try: want=[['NULL' if x is None else format(x,'f') if isinstance(x,D) else str(x) for x in l] for l in con.execute(q).fetchall()]
    except Exception as e: want='E '+str(e)[:80]
    got=[l.split(',') for l in r.stdout.strip().split('\n')[1:]] if r.returncode==0 else 'E '+r.stderr.strip()[:120]
    if isinstance(got,str) or isinstance(want,str):
        if isinstance(got,str)!=isinstance(want,str): err+=1; print('ERR',q,'\n  D',str(want)[:120],'\n  I',str(got)[:140]) if err<9 else 0
    elif got!=want: bad+=1; print('BAD',a[1:-1],q,'\n  D',want[:3],'\n  I',got[:3]) if bad<6 else 0
print(Q,'queries',bad,'wrong',err,'one-sided errors',seed)
sys.exit(bool(bad))
