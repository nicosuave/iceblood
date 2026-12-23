# random aggregates and windows that put values together, against DuckDB: gathers.py BIN N SEED [iceblood options]
# Reads the tables of ../sql-compare/fuzz.py (its README says how to make them) .
from place import TESTS
import sys,random,subprocess,csv,io,duckdb,concurrent.futures as cf
R=random.Random(int(sys.argv[3])); N=int(sys.argv[2]); c=R.choice
con=duckdb.connect(); con.execute('set threads=2')
for t in ('t1','t2','t3','t4','t5'): con.execute(f"create table {t} as select * from '{TESTS}/fuzz/lake/{t}.parquet'")
COLS=['k','g','d','ts','m','x','s','b','id']; KEYS=['k','g','d','s','b','id % 7','id % 300','year(d)']
def val(a):
    r=R.random(); x=c(COLS)
    if r<.7: return f'{a}.{x}'
    if r<.8: return f"[{a}.{x}, {a}.{x}]"
    if r<.9: return "{'p': %s.%s, 'q': %s.id}"%(a,x,a)
    return c([f'{a}.k + 1',f'upper({a}.s)',f'coalesce({a}.s, \'none\')',f'{a}.m * 2',f'case when {a}.b then {a}.g end'])
def how(): return c(['',' desc'])+c(['','',' nulls first',' nulls last'])
def order(a):
    ks=[f'{a}.{x}{how()}' for x in R.sample(COLS[:-1],R.randint(0,2))]
    return ', '.join(ks+[f'{a}.id{c([""," desc"])}'])
def flt(a): return c(['']*4+[f' filter ({a}.k > 2)',f' filter (where {a}.b)',f' filter (where {a}.s is null)',f" filter (where {a}.id % 5 = 0)"])
def call(a,win=False):
    r=R.random(); f=flt(a)
    if r<.3: return f'{c(["list","array_agg"])}({val(a)} order by {order(a)}){f}'
    if r<.42:
        v=val(a); return f'list(distinct {v} order by {v}{how()}){f}'
    if r<.55:
        v=c([f'{a}.s',f'{a}.k',f'upper({a}.s)',f'{a}.d']); s=c(["', '","''","'|'"])
        return f'{c(["string_agg","group_concat"])}({v}, {s} order by {order(a)}){f}'
    if r<.6:
        return f"string_agg(distinct {a}.s, '/' order by {a}.s{how()}){f}"
    if r<.7: return f'{c(["min","max"])}({a}.{c(COLS)}, {c([1,2,3,50])}){f}'
    if r<.8: return f'{c(["arg_min","arg_max","min_by","max_by"])}({val(a)}, {a}.id{c(["",", 2",", 5"])}){f}'
    if r<.93: return f'{c(["first","last","any_value","arbitrary"])}({a}.{c(COLS)} order by {order(a)}){"" if win else f}'
    return c([f'count(*){f}',f'sum({a}.k){f}',f'count(distinct {a}.s){f}',f'sum({a}.k order by {a}.id){f}'] if not win else [f'count(*){f}',f'sum({a}.k){f}',f'min({a}.s){f}'])
def source(a):
    t=c(['t1','t2','t3','t4','t5']); r=R.random(); w=''
    if R.random()<.5: w=' where '+c([f'{a}.k > 1',f'{a}.g is not null',f"{a}.s < 'c'",f'{a}.id < 40',f'{a}.id < 0',f'{a}.b'])
    return f'{t} {a}{w}'
def query():
    r=R.random(); a='a'; s=source(a)
    if r<.35:
        ks=[k if '(' not in k else k for k in R.sample(KEYS,R.randint(0,2))]
        ks=[k.replace('id',f'{a}.id') if 'id' in k else k.replace('(d)',f'({a}.d)') if '(' in k else f'{a}.{k}' for k in ks]
        g=''
        if ks: g=' group by '+c([', '.join(ks),', '.join(ks),f'rollup({", ".join(ks)})',f'cube({", ".join(ks)})'])
        its=ks+[call(a) for _ in range(R.randint(1,4))]
        if ks and R.random()<.2: g+=f' having len({"list("+a+".id)"}) > 1'
        return f'select {", ".join(its)} from {s}{g}'
    if r<.6:
        s=s if ' id < ' in s else s; over=[]
        for _ in range(R.randint(1,3)):
            p=c(['',f'partition by {a}.k ',f'partition by {a}.g, {a}.b ',f'partition by {a}.id % 11 '])
            o=c(['',f'order by {order(a)} ',f'order by {order(a)} ',f'order by {a}.k '])
            f=''
            if o and '.id' in o and R.random()<.6: f=c(['rows between 2 preceding and 1 following','rows between 1 following and 3 following','rows between 5 preceding and 3 preceding','rows between unbounded preceding and current row','rows between current row and 4 following'])
            over.append(f'{call(a,True)} over ({p}{o}{f})')
        return f'select {a}.id, {", ".join(over)} from (select * from {c(["t1","t2","t3","t5"])} where id < {c([10,60,200])}) {a}'
    if r<.75:
        o=order('b'); lim=c(['','',' limit 7']); v=c(COLS)
        inner=f'select b.{v} v, b.k from {source("b")} order by {o}{lim}'
        it=c(['list(v)','string_agg(v::varchar)','list(v), count(*)','last(v)','list(v) filter (k > 2)','first(v), list(v)']); it='list(v)' if v in 'x ts' and 'string' in it else it
        g=c(['','',' group by k']); k='k, ' if g else ''
        return f'with q as ({inner}) select {k}{it} from q{g}' if R.random()<.5 else f'select {k}{it} from ({inner}) q{g}'
    if r<.9:
        return f'select a.id, (select {call("b")} from {c(["t1","t2","t3"])} b where b.{c(["k","g","id"])} = a.{c(["k","g","id"])}) from {c(["t1","t2","t3"])} a where a.id < 30'
    return f'select a.g, {call("a")}, {call("b")} from t1 a join t2 b on a.id = b.id group by a.g'
Q=[query() for _ in range(N)]
def ask(s):
    try: r=subprocess.run([sys.argv[1],*sys.argv[4:],'--warehouse',f'{TESTS}/fuzz/lake',s],env={},capture_output=True,text=True,timeout=90)
    except subprocess.TimeoutExpired: return s,'TIMEOUT'
    return s,('ERR '+r.stderr.strip()[:300] if r.returncode else list(csv.reader(io.StringIO(r.stdout)))[1:])
def norm(x):
    if x is None: return 'NULL'
    return x
bad=ref=err=0
csv.field_size_limit(1<<30)
with cf.ThreadPoolExecutor(4) as ex:
    for s,g in ex.map(ask,Q):
        try:
            cur=con.execute(f'select columns(*)::varchar from ({s})'); w=[[norm(x) for x in y] for y in cur.fetchall()]
        except Exception as e: err+=1; print('DUCK',s,str(e)[:150]) if err<4 else 0; continue
        if isinstance(g,str) and 'not supported' in g: ref+=1; print('REF',g[:120],'\n   ',s) if ref<4 else 0; continue
        if isinstance(g,str) or sorted(g)!=sorted(w):
            bad+=1
            if bad<9:
                print('DIFF',s)
                if isinstance(g,str): print('   ',g)
                else:
                    x=[r for r in sorted(g) if r not in w][:2]; y=[r for r in sorted(w) if r not in g][:2]; print('   ',str(x)[:400],'\n   ',str(y)[:400])
print(N,'queries',bad,'different',ref,'refused',err,'DuckDB errors')
sys.exit(bool(bad))
