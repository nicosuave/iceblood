# passed_bounds.py BIN SEED N: filters and join keys that go below windows on columns equal to a partition key, MIN and MAX
# over joins and unions, and the first groups of a UNION ALL, against DuckDB. Prints how many runs skipped a row group or
# page that a bound had ruled out.
from place import TESTS
import csv,io,os,random,re,subprocess,sys,duckdb
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); D=f'{TESTS}/passed_bounds'; os.makedirs(D,exist_ok=True)
c=duckdb.connect(); c.execute('set threads=2')
def table(name,start,n,nulls):
    if os.path.exists(f'{D}/{name}.parquet'): return
    hole=lambda e,k: f'case when hash(i,{k})%{nulls}=0 then null else {e} end'
    c.execute(f"""copy (select i id, {hole('i//5',1)} k, {hole(f'(hash(i,2)%{n})::bigint-{n//2}',2)} r, {hole('(hash(i,3)%40)::integer',3)} g,
        {hole("date '2020-01-01'+(i//50)::integer",4)} d, {hole('(i::decimal(12,2)/7)::decimal(12,2)',5)} m, {hole("case when hash(i,9)%500=0 then 'nan'::double else i/3.0 end",6)} x,
        {hole("printf('%06d',i//3)",7)} s, {hole('i//5+(hash(i,8)%2)::bigint',8)} k2 from range({start},{start+n}) t(i) order by i) to '{D}/{name}.parquet' (row_group_size 2048)""")
table('a',0,60000,11); table('b',60000,40000,1000000007); table('c',-20000,30000,3); table('d',0,300,9); table('e',5,40,1000000007)
for t in 'abcde': c.execute(f"create view {t} as from '{D}/{t}.parquet'")
big=lambda: R.choice('abc')
COLS=['id','k','r','g','d','m','x','s']
def cond(a): return R.choice([f'{a}.g<{R.randrange(1,40)}',f'{a}.r%7<>1',f'{a}.k>{R.randrange(-100,9000)}',f"{a}.s like '%{R.randrange(10)}'",f'{a}.m is not null',f'{a}.id<{R.randrange(70000)}','true','true'])
def value(col):
    return {'d':f"date '2020-01-01'+{R.randrange(1900)}",'s':f"'{R.randrange(20000):06d}'"}.get(col,str(R.randrange(12000)))
def windows():
    t,u=big(),R.choice(['a','c','d']); a,b=R.choice([('k','k2'),('k2','k'),('k','k'),('id','k'),('r','k'),('s','s'),('x','m'),('x','x'),('d','d')])
    part=R.choice([f'p.{a}',f'p.{a}',f'p.{a}, p.g',f'q.{b}']); part2=R.choice([part,part,'p.g',f'p.{a}'])
    how=R.choice(['join','join','join','left join','full join','right join']); calls=f'row_number() over (partition by {part} order by p.id, q.id) n'
    if R.random()<.4: calls+=f', count(*) over (partition by {part2}) o'
    if R.random()<.3: inner=f'select p.id, p.{a} v, p.{b} w, {calls.replace("q.","p.")} from {t} p where p.{a}=p.{b} and {cond("p")}'
    else: inner=f'select p.id, q.id qid, p.{a} v, q.{b} w, {calls} from {t} p {how} {u} q on p.{a}=q.{b} and q.id<{R.choice([400,3000])} where {cond("p")}'
    z=R.choice(['v','w','w'])
    if R.random()<.5: return f"select * from ({inner}) z where {R.choice([f'z.{z}={value(b if z=="w" else a)}',f'z.{z}<{value(b)}',f'z.{z} is null',f'z.{z} is not null and z.id<900'])}"
    return f"select z.* from ({inner}) z {R.choice(['join','semi join','anti join'])} e on z.{z}=e.{R.choice(['id','k']) if a!='d' and a!='s' else a}"
def source(cols):
    # Rows of one table, of a join or of a union.
    def one():
        t=big(); w=R.random()
        if w<.35: return f"select {', '.join('p.'+x for x in cols)} from {t} p where {cond('p')}"
        how=R.choice(['join','join','left join','right join','full join','semi join','anti join']); on=R.choice(['p.g=q.id','p.k=q.k','p.id=q.id','p.g=q.g and p.id>q.r','p.k=q.k and q.g<9'])
        q=R.choice('ped') if how in ('join','left join','semi join','anti join') else R.choice('de'); q='d' if q=='p' else q
        of='q' if how in ('join','left join','right join','full join') and R.random()<.2 else 'p'
        return f"select {', '.join(of+'.'+x for x in cols)} from {t} p {how} {q} q on {on} where {cond('p') if R.random()<.7 else 'true'}"
    return ' union all '.join(one() for _ in range(R.choice([1,1,2,2,3])))
def extremes():
    x=R.choice(COLS); f=R.choice(['min','max']); y=R.choice([f'{f}(z.{x})']*5+[f'{f}(z.{x}), {f}(z.{x})+1' if x in ('id','k','r','g') else f'{f}(z.{x})',f'min(z.{x}), max(z.{x})',f'{f}(z.{x}) filter (where z.g>{R.randrange(41)})',f'{f}(z.{x}), count(*)'])
    return f"select {y} from ({source(list(dict.fromkeys([x,'g'])))}) z{R.choice(['','',f' where z.g<>{R.randrange(40)}'])}"
def groups():
    x=R.choice(COLS); key=R.choice([x,x,f'{x}, g' if x!='g' else 'g, r']); by=key.split(', ')
    order=', '.join(f"{b} {R.choice(['asc','desc'])} nulls {R.choice(['first','last'])}" for b in by)
    return f"select {key}, count(*) n, min(id) least from ({source(list(dict.fromkeys([*by,'id'])))}) z group by {key} order by {order} limit {R.choice([1,5,40])}{R.choice(['','',' offset 3'])}"
def norm(v):
    if v is None or v in ('NULL',''): return 'NULL'
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v).lower()
bad=skipped=0
for i in range(N):
    q=R.choice([windows,extremes,extremes,groups])()
    want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    p=subprocess.run([B,'--stats',*os.environ.get('OPTS','').split(),re.sub(r'\b(from|join) ([a-e])\b',lambda m: f"{m[1]} '{D}/{m[2]}.parquet'",q)],capture_output=True,text=True)
    got=sorted([norm(v) for v in x] for x in [x for x in csv.reader(io.StringIO(p.stdout))][1:])
    skipped+=any(int(x)>0 for x in re.findall(r'past_bar: (\d+)',p.stderr))
    if p.returncode or got!=want:
        bad+=1; print('BAD',q,p.stderr[-300:] if p.returncode else '',[x for x in got if x not in want][:3],[x for x in want if x not in got][:3],len(got),len(want),flush=True)
print(seed,'runs',N,'bad',bad,'past a bound',skipped)
sys.exit(bool(bad))
