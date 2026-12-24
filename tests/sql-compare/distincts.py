# count(distinct) and other distinct aggregates over numbers and texts, in few and many groups, over UNION ALLs and joins, against DuckDB. BIN SEED N [sets].
# With `sets` all queries with keys use grouping sets.
# A third of the queries with keys use ROLLUP, CUBE or GROUPING SETS. tiny.sh lowers the sizes at which workers move values to the table that they share. A third of the queries run under a memory limit, and half without grouping by keys and values first.
from place import TESTS
import sys,os,math,random,subprocess,duckdb,csv,io
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
D=f'{TESTS}/distincts'; os.makedirs(D,exist_ok=True)
for name,n in [('a',150_000),('b',40_000),('e',300),('f',6_000)]:
    if not os.path.exists(f'{D}/{name}.parquet'):
        c.execute(f"""copy (select i::bigint id, (hash(i,1)%7)::int g, case when hash(i,2)%9=0 then null else ['ios','android','web','tv'][1+(hash(i,3)%4)::int] end p,
          'e'||(sqrt(hash(i,4)%2500))::int ev, case when hash(i,5)%11=0 then null else cast(md5(((hash(i,6)%60000))::varchar) as uuid)::varchar end u,
          case when hash(i,7)%50=0 then '' else repeat(chr(97+(hash(i,8)%26)::int),(hash(i,9)%40)::int)||(hash(i,10)%3000) end s,
          case when hash(i,11)%13=0 then null else (hash(i,12)%50000)::bigint*1000003-9000000000 end n, (hash(i,13)%200)::int k,
          ((hash(i,14)%20000)::int/8.0)::double x, date '2020-01-01'+(hash(i,15)%4000)::int d, (hash(i,16)%100000)::decimal(12,2)/100 m, hash(i,17)%2=0 b,
          -- UUIDs, some in upper case or cut short, between the least and the greatest.
          case when hash(i,18)%90=0 and w between '1' and 'e' then upper(w) when hash(i,18)%90=1 and w between '1' and 'e' then w[:20] when hash(i,18)%90<9 then null else w end w
          from (select i, cast(md5((hash(i,19)%30000)::varchar) as uuid)::varchar w from range({n}) t(i))) to '{D}/{name}.{os.getpid()}' (format parquet, row_group_size 20000)""")
        os.replace(f'{D}/{name}.{os.getpid()}',f'{D}/{name}.parquet')
V=['u','u','u','w','w','s','s','n','n','k','x','d','m','b','id','u||p','lower(s)','n%1000','coalesce(u,s)','n::hugeint*id','(id%1000)*9007199254740993::hugeint*n',"case when g=1 then u end",'length(s)']
# Other aggregates of distinct numbers. The doubles are multiples of 1/8, so their sums are exact in any order.
X=['n','n','k','id','id%1000','n%1000','m','x','x','k::double','(id%1000)*9007199254740993','-n','n::hugeint*id',"case when g=1 then n end",'length(s)']
F=['sum','sum','sum','avg','avg','stddev_samp','var_pop','count','min','max']
def gen():
    keys=R.sample(['g','p','ev','lower(ev)','b','k','id%3','s','n%7','d','id//3','id//20000','greatest(id//3,40000)'],C([0,1,1,2,2,3]))
    where=lambda: C(['','','',f' where k<{C([1,20,150])}'," where regexp_matches(ev,'^e[1-4]')",' where id<0',' where u is not null'])
    one=lambda: f"select * from '{D}/{C('aaabbeff')}.parquet'{where()}"
    src=C([one(),one(),' union all '.join(one() for _ in range(C([2,3,5]))),f"select x.* from '{D}/a.parquet' x join '{D}/e.parquet' y on x.k=y.k where y.id<100",
        # Keys named by the build side's dictionary.
        f"select x.* replace (y.ev as ev, y.p as p) from '{D}/a.parquet' x join '{D}/e.parquet' y on x.k=y.k where y.id<{C([20,300])}",
        f"select x.* replace (y.ev as ev, y.p as p) from ({' union all '.join(one() for _ in range(3))}) x join '{D}/e.parquet' y on x.k=y.k where y.id<20"])
    aggs=[f'count(distinct {C(V)})'+(f' filter (where k<{C([5,100])})' if R.random()<.15 else '') for _ in range(C([1,1,1,2,3]))]
    if R.random()<.5: aggs=aggs[1:]
    aggs+=[f'{C(F)}(distinct {C(X)})'+(f' filter (where k<{C([5,100])})' if R.random()<.15 else '') for _ in range(C([0,1,2,3] if aggs else [1,2,3]))]
    aggs+=R.sample(['count(*)','min(s)','max(u)','sum(n)','avg(k)','max(d)','count(u)','min(x)','sum(distinct k)','avg(distinct n)','any_value(g)*0','max(length(s))'],C([0,1,2,4])); R.shuffle(aggs)
    ks=[f'k{i}' for i in range(len(keys))]; vs=[f'v{i}' for i in range(len(aggs))]
    cols=', '.join(f'{e} {n}' for e,n in zip(keys+aggs,ks+vs)); by=', '.join(map(str,range(1,len(ks)+1)))
    group='' if not ks else f' group by {by}'
    if ks and (R.random()<.35 or sys.argv[4:]):
        sets=lambda: ', '.join('('+', '.join(map(str,sorted(R.sample(range(1,len(ks)+1),R.randint(0,len(ks))))))+')' for _ in range(R.randint(1,4)))
        group=f' group by {C(["rollup","cube"])}({by})' if R.random()<.7 else f' group by grouping sets({sets()}{C([""," ,("+by+")"])})'; cols+=', '+', '.join(f'grouping({k}) z{i}' for i,k in enumerate(keys)); ks+=[f'z{i}' for i in range(len(ks))]
    q=f"select {cols} from ({src}) q{group}{C(['','','',' having count(*)>5'])}"
    if ks and R.random()<.4: return f"select count(*), {', '.join(f'min({v}), max({v})' for v in vs)}, {', '.join(f'count({k}), max({k})' for k in ks)} from ({q}) z"
    return f"select {', '.join(ks+vs)} from ({q}) z"+(f" order by {', '.join(k+' nulls last' for k in ks)} limit 3000" if ks else '')
def norm(v):
    if v is None or v=='NULL': return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return float(v)
    except (ValueError,TypeError): return str(v)
def same(a,b): return a==b or isinstance(a,float) and isinstance(b,float) and math.isclose(a,b,rel_tol=1e-9)
ok=bad=err=rows=0
for i in range(N):
    q=gen()
    try: want=[[norm(v) for v in x] for x in c.execute(q).fetchall()]
    except duckdb.Error as e: err+=1; print(str(e)[:150]) if err<3 else 0; continue
    rows+=len(want)>0
    opt=C([[],[],['--memory',C(['1','4','16','40'])]])+C([[],['--without','pairs-first'],['--without','id-texts']])
    r=subprocess.run([B,'--no-init',*opt,q],capture_output=True,text=True)
    got=[[norm(v) for v in (x or [''])] for x in csv.reader(io.StringIO(r.stdout))][1:]
    if r.returncode or len(got)!=len(want) or not all(len(x)==len(y) and all(map(same,x,y)) for x,y in zip(got,want)):
        bad+=1; d=[(a,b) for a,b in zip(got,want) if a!=b][:2]; print('BAD',opt,q,r.stderr[-600:],d,len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'duckdb refused',err,'with rows',rows)
sys.exit(bool(bad))
