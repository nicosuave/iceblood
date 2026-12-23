# scattered.py BIN SEED N: joins of tables whose keys lie far apart, such as random numbers, against DuckDB. A build of
# tiny.sh filters by such keys with a sieve from 17 keys on, others from 65,537 on.
from place import TESTS
import sys,random,subprocess,duckdb,csv,io,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
D=f'{TESTS}/scattered'; os.makedirs(D,exist_ok=True)
# `h` is a random whole number, `i` one of 32 bits, `m` a decimal, `t` a moment, `s` a text, `u` a UUID, `l` a list and
# `w` one of few texts. `o` is a text that sorts by `n`, as ids do that begin with a time. All but the last are null for some rows, and all are made from `n`, so that tables meet in them.
MADE="""select n, case when n%11<>0 then (hash(n)>>1)::bigint*(case when n%2=0 then 1 else -1 end) end h, case when n%7<>1 then (hash(n)%4000000000)::bigint::integer-0 end i,
 case when n%13<>2 then ((hash(n)%99999999999999)::bigint/100.0)::decimal(18,2) end m, case when n%9<>3 then make_timestamp((hash(n)%4000000000000000)::bigint) end t, case when n%10<>4 then md5(n::varchar) end s, case when n%12<>5 then concat('id-',lpad(n::varchar,6,'0'),md5(n::varchar)) end o, case when n%8<>5 then md5((n+1)::varchar)::uuid end u, case when n%6<>0 then [n, n%7] end l, 'w'||(n%40) w, v, g
 from (select {n} n, r v, r%5 g from range({rows}) x(r)) {order}""".replace('(hash(n)%4000000000)::bigint::integer-0','((hash(n)%4000000000)::bigint-2000000000)::integer')
T={'big':(9000,'(hash(r)%3000)::bigint',''),'mid':(1500,'(hash(r+7)%3000)::bigint','order by h'),'few':(300,'r*7',''),'one':(12,'r*91',''),'far':(700,'r*5+1','order by v desc'),'nil':(0,'r',''),'old':(9000,'r//2','order by n'),'part':(400,'r+1000','')}
for t,(rows,n,order) in T.items():
    c.execute(f"copy ({MADE.format(rows=rows,n=n,order=order)}) to '{D}/{t}.parquet' (row_group_size 2048, compression zstd)")
    c.execute(f"create view {t} as from '{D}/{t}.parquet'")
K=['h','h','h','i','m','t','s','s','s','o','o','o','u','l','w','n']
def side(t,a):
    w=R.choice(['','','g<2','v%3=0','n<300','n between 1100 and 1300','g=1','v<100','h>0','n%2=0']); return f"(select * from {t}{' where '+w if w else ''}) {a}" if R.random()<.8 else f'{t} {a}'
def gen():
    names=[R.choice(['big','big','old','old','mid','few','far','part']),R.choice(list(T))]+([R.choice(list(T))] if R.random()<.4 else [])
    q=side(names[0],'a'); seen=['a']
    for i,t in enumerate(names[1:]):
        x='bc'[i]; ks=R.sample(K,1 if R.random()<.8 else 2)
        kind=R.choice(['','','','','left ','right ','full ','semi ','anti '] if i==0 else ['','','left ','semi '])
        on=' and '.join(f'{R.choice(seen)}.{k}={x}.{k}' for k in dict.fromkeys(ks))
        if R.random()<.1: on+=f' and {x}.g<3'
        q+=f' {kind}join {side(t,x)} on {on}'
        if kind not in ('semi ','anti '): seen.append(x)
    a=R.choice(seen); z=R.choice(seen); w=R.choice(['','','',f' where {a}.h>0',f' where {a}.s is not null',f' where {a}.h in (select h from {R.choice(list(T))} where g<4)',f' where {a}.h not in (select h from few where h is not null)'])
    r=R.random()
    if r<.4: return f'select count(*), count({a}.h), sum({z}.v), min({a}.m), max({z}.s) from {q}{w}'
    if r<.7: return f'select {a}.g, count(*), sum({z}.v), count(distinct {z}.h) from {q}{w} group by 1'
    return f'select {a}.h, {z}.v from {q}{w} order by all limit 40'
def norm(v):
    if v is None or v in ('NULL',''): return 'NULL'
    try: return '%.17g'%float(v) if not str(v).lstrip('-').isdigit() else str(int(v))
    except (ValueError,TypeError): return str(v).lower()
ok=bad=skip=0
for i in range(N):
    q=gen()
    try: want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: skip+=1; continue
    ours=q
    for t in T: ours=ours.replace(f'from {t} ',f"from '{D}/{t}.parquet' ").replace(f'from {t})',f"from '{D}/{t}.parquet')").replace(f'join {t} ',f"join '{D}/{t}.parquet' ")
    r=subprocess.run([B,*os.environ.get('OPTS','').split(),ours],capture_output=True,text=True,timeout=120)
    got=sorted([norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
    if r.returncode or got!=want: bad+=1; print('BAD',ours.replace(D+'/',''),r.stderr[-300:] if r.returncode else '',[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'skipped',skip)
sys.exit(bool(bad))
