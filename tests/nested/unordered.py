# random lists and strings that a grouping makes in no order, and what reads equal ones of them, against DuckDB:
# unordered.py BIN N SEED [iceblood options]. Reads the tables of ../sql-compare/fuzz.py, as gathers.py does.
from place import TESTS
import sys,random,subprocess,csv,io,duckdb,concurrent.futures as cf
R=random.Random(int(sys.argv[3])); N=int(sys.argv[2]); c=R.choice
con=duckdb.connect(); con.execute('set threads=2')
for t in ('t1','t2','t3','t4','t5'): con.execute(f"create table {t} as select * from '{TESTS}/fuzz/lake/{t}.parquet'")
# Keys close together, far apart, uneven, of several columns, and of text.
KEYS=['k','g','d','s','b','m','ts','id','id // 3','id % 7','id % 300','id * 1000003','case when id = 5 then 900000 else id // 4 end','-id','year(d)',"s || (id % 50)::varchar",'nullif(id % 40, 3)']
VALS=['k','g','d','ts','m','s','b','id']
def flt(): return c(['']*4+[' filter (k > 2)',' filter (where b)',' filter (where s is null)',' filter (where false)'])
def text():
    'one string for a group: its parts are alike, or put in order, so that it has one value'
    r=R.random(); s=c(["', '","''","'|'","'--> '"])
    if r<.35: return f"string_agg('x', {s}){flt()}"
    if r<.6: return f'string_agg(s, {s} order by s){flt()}'
    if r<.8: return f'string_agg(k::varchar, {s} order by k){flt()}'
    return f"list_aggregate(list_sort(string_split(string_agg({c(['s','k::varchar','upper(s)'])}, '|'){flt()}, '|')), 'string_agg', '|')"
def alist():
    v=c(VALS); return c([f'list_sort(list({v}){flt()})',f'len(list({v}){flt()})',f'list_sort(list({{\'p\': {v}, \'q\': id}}){flt()})'])
def other(): return c(['count(*)','sum(k)','min(s)','max(ts)','count(distinct g)','sum(m)','min(s) filter (b)'])
def query():
    t=c(['t1','t2','t3','t4','t5']); ks=R.sample(KEYS,c([1,1,1,2,3])); r=R.random()
    k=', '.join(ks); src=t+c(['','',' where id % 3 = 1',' where k = 2',' where false'])
    if r<.4: return f'select {k}, {", ".join(c([text,alist,other])() for _ in range(R.randint(1,3)))} from {src} group by {k}'
    q=f'(select {ks[0]} a, {text()} x, {other()} n from {src} group by {k})'
    if r<.55: return f'select x, count(*), min(a) from {q} group by x'
    if r<.6: return f'select x, n, count(*), count(distinct a) from {q} group by {c(["rollup(x, n)","rollup(n, x)","cube(x, n)"])}'
    if r<.65: return f'select count(distinct x), min(x), max(length(x)), count(x) from {q}'
    if r<.75: return f'select distinct x from {q}'
    if r<.83: return f'select x, row_number() over (partition by x order by a, n) from {q} qualify count(*) over (partition by x) > 1'
    if r<.9: return f'select count(*), min(q.x) from {q} q join (select distinct x from {q}) p on p.x = q.x'
    if r<.95: return f"select x from {q} {c(['union','intersect','except'])} select s from t2"
    return f'select g, {text()} from {src} group by {c(["rollup(g, b)","grouping sets ((g), (b), ())","cube(g, b)"])}'
def ask(s):
    try: r=subprocess.run([sys.argv[1],*sys.argv[4:],'--folder',f'{TESTS}/fuzz/lake',s],env={},capture_output=True,text=True,timeout=90)
    except subprocess.TimeoutExpired: return s,'TIMEOUT'
    return s,('ERR '+r.stderr.strip()[:300] if r.returncode else [x or [''] for x in csv.reader(io.StringIO(r.stdout))][1:])
bad=ref=err=0
csv.field_size_limit(1<<30)
with cf.ThreadPoolExecutor(4) as ex:
    for s,g in ex.map(ask,[query() for _ in range(N)]):
        try: w=[['NULL' if x is None else x for x in y] for y in con.execute(f'select columns(*)::varchar from ({s})').fetchall()]
        except Exception as e: err+=1; print('DUCK',s,str(e)[:150]) if err<4 else 0; continue
        if isinstance(g,str) and 'not supported' in g: ref+=1; print('REF',g[:120],'\n   ',s) if ref<4 else 0; continue
        if isinstance(g,str) or sorted(g)!=sorted(w):
            bad+=1
            if bad<9:
                print('DIFF',s)
                if isinstance(g,str): print('   ',g)
                else:
                    x=[r for r in sorted(g) if r not in w][:2]; y=[r for r in sorted(w) if r not in g][:2]; print('   ',str(x)[:300],'\n   ',str(y)[:300])
print(N,'queries',bad,'different',ref,'refused',err,'DuckDB errors')
sys.exit(bool(bad))
