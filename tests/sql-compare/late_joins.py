# late_joins.py BIN SEED N: top-N queries over joins that only add columns to the rows found, with and without a grouping, against DuckDB.
# Keys of the joined tables are unique, repeat, lack some of the values or are null; sort keys tie often or never. Rows that tie may
# come in any order, so the sort keys must be DuckDB's in order, and each row one of all its rows.
# Run it on a build of tiny.sh, where small tables take these ways, and on a normal one with SCALE=60.
import sys,os,random,subprocess,duckdb,csv,io,tempfile,collections
B,seed,N=os.path.abspath(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
SCALE=int(os.environ.get('SCALE','1')); csv.field_size_limit(1<<30)
def write(d,t,q): c.execute(f"copy ({q}) to '{d}/{t}.parquet' (row_group_size {C([2048,2048,100000])}, compression {C(['zstd','snappy'])})")
def make(d):
    n=C([300,2000,6000])*SCALE; m=C([200,1500,3000])*SCALE; s=R.randrange(10**6); lone=C([0,0,0,1])
    odd=C(['','','','twice','twice','many','lacks','lacks one'])
    # Customers, in or out of the order of their key, one more or less.
    k=C(['i',f'(i*7919+{s})%{m}']) if m%7919 else 'i'
    src=f"select {k} k, i from range({m}) r(i)"
    if odd=='twice': src+=f" union all select {R.randrange(m)}, {m}+x from range({C([1,3])}) z(x)"
    if odd=='many': src+=f" union all select i%{m//C([2,20])}, {m}+i from range({m//15}) z(i)"
    if odd=='lacks': src=f"select * from ({src}) where k%{C([3,50])}<>1 or k in (0,{m-1})"
    if odd=='lacks one': src=f"select * from ({src}) where k<>{R.randrange(1,m-1)}"
    write(d,'cust',f"select k::{C(['int','bigint'])} c_key, 'name '||i c_name, case when i%9>0 then 'note '||i%40 end c_note, i*3 c_num, (hash(i,{s})%{C([5,25])})::int c_nat from ({src})")
    write(d,'nat',f"select i::int n_key, 'nation '||i n_name from range({C([25,25,24,5])}) r(i)"+C(['','',' union all select 3, \'again\'']))
    nulls=C([0,0,0,200,5]); date=C([3,2400]); amt=C([4,300,10**9,10**9,10**9])
    key=f"(hash(i,{s})%{m})::{C(['int','bigint'])}"
    write(d,'ord',f"select (i*4+i%3)::bigint o_key, {f'case when hash(i,8)%{nulls}=0 then null else {key} end' if nulls else key} o_cust, date '1995-01-01'+(hash(i,3)%{date})::int o_date, {C([f'(hash(i,4)%{amt})::decimal(15,2)/100',f'(hash(i,4)%{amt})::bigint',f'case when i%50>0 then (hash(i,4)%{amt})::int end'])} o_amt, (hash(i,5)%10)::int o_q, 'comment '||i o_text from range({n}) r(i)")
    write(d,'line',f"select ((i//{C([1,3])}*4+(i//{C([1,3])})%3))::bigint l_key, (hash(i,6)%50)::int l_qty, (hash(i,7)%90001)::int l_price from range({n*C([1,2])}) r(i)")
def gen(d):
    f={t:f"read_parquet('{d}/{t}.parquet') {t}" for t in ('cust','nat','ord','line')}
    ts=['ord','cust']; on=['c_key=o_cust']
    if C([0,1]): ts.append('nat'); on.append('c_nat=n_key')
    lines=C([0,0,1]); grouped=lines or C([0,0,1])
    if lines: ts.append('line'); on.append('o_key=l_key')
    w=[]
    if C([0,0,1]): w.append(C(['o_q<5','o_date<date \'1997-01-01\'',"o_text like '%7%'"]))
    if C([0,0,0,0,1]): w.append(C(["c_nat<4","c_num%2=0","c_name<>'name 7'"]))
    if C([0,0,1]): w.append(f"o_key in (select l_key from {f['line']} group by 1 having sum(l_qty)>{C([20,45])})")
    cols=['c_key','c_name','c_note','c_num','o_cust','o_date','o_amt','o_q','o_text','o_key']+(['n_name','n_key'] if 'nat' in ts else [])
    pick=R.sample(cols,C([2,3,5]))
    if C([0,0,1]): pick.append(C(['c_name','c_num','o_cust','o_date']))
    pick=list(dict.fromkeys(pick)); aggs=[]
    if grouped:
        for x in C([['o_key','c_key'],['o_key','o_cust'],['c_key'],['o_cust'],['o_key'],[]]):
            if x not in pick: pick.append(x)
        aggs=[C(['sum(o_q)','count(*)','max(o_amt)','min(c_name)','sum(o_q+1)'] + (['sum(l_qty)']*4 if lines else [])) for _ in range(C([1,1,2]))]
    out=[(C([p,p,p,p,p,f'upper({p}::varchar)' if not grouped else p]),f'x{i}') for i,p in enumerate(pick)]+[(a,f'a{i}') for i,a in enumerate(aggs)]
    names=[b for _,b in out]; plain=[f'x{pick.index(p)}' for p in ('o_amt','o_amt','o_amt','o_date','o_key') if p in pick and out[pick.index(p)][0]==p]
    keys=list(dict.fromkeys(([C(plain)] if plain and C([1,1,1,0]) else [])+R.sample(names,C([0,1,1,2])))) or [names[0]]
    q=f"select {', '.join(f'{a} {b}' for a,b in out)} from {', '.join(f[t] for t in R.sample(ts,len(ts)))} where {' and '.join(on+w)}"
    if grouped: q+=f" group by {', '.join(pick)}"+C(['','','',' having count(*)>1',' having sum(o_q)>8'])
    order=', '.join(k+C([' desc','',' desc nulls last',' nulls first']) for k in keys)
    return q,order,[names.index(k) for k in keys],C([1,5,20,100]),C([0,0,0,3,40])
def norm(v): return 'NULL' if v is None else str(v)
ok=bad=used=repeats=drops=ties=0
for i in range(N):
    with tempfile.TemporaryDirectory() as d:
        make(d)
        for _ in range(8):
            q,order,at,lim,off=gen(d); tail=f" order by {order} limit {lim}"+(f" offset {off}" if off else '')
            whole=c.execute(q+f" order by {order}").fetchall(); want=whole[off:off+lim]
            all_=collections.Counter(tuple(map(norm,r)) for r in whole)
            r=subprocess.run([B,'--no-init','--stats','--workers',C(['1','3']),*C([[],[],['--cache-memory','0']]),q+tail],capture_output=True,text=True)
            got=list(csv.reader(io.StringIO(r.stdout)))[1:]; got=got[:len(want)] if len(got)>=len(want) else got
            used+='tables joined to the rows found' in r.stderr+r.stdout; repeats+='wait repeats rows' in r.stderr+r.stdout; drops+='wait drops rows' in r.stderr+r.stdout; ties+='rows tie in the keys' in r.stderr+r.stdout
            mine=collections.Counter(map(tuple,got))
            if r.returncode or [[x[k] for k in at] for x in got]!=[[norm(x[k]) for k in at] for x in want] or mine-all_: bad+=1; print('BAD',q+tail,r.stderr[-300:] if r.returncode else '',got[:2],want[:2],len(got),len(want),flush=True)
            else: ok+=1
print(seed,'ok',ok,'bad',bad,'joined last',used,'fell back for repeats',repeats,'missing rows',drops,'ties',ties)
sys.exit(bool(bad))
