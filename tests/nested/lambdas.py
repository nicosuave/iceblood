# random lambdas against DuckDB: lambdas.py BIN N SEED [iceblood options]
# Reads the tables of ../sql-compare/fuzz.py (its README says how to make them) .
from place import TESTS
import sys,random,subprocess,csv,io,duckdb,concurrent.futures as cf
R=random.Random(int(sys.argv[3])); N=int(sys.argv[2]); c=R.choice; n=[0]
con=duckdb.connect(); con.execute('set threads=2')
for t in ('t1','t2','t3','t4','t5'): con.execute(f"create table {t} as select * from '{TESTS}/fuzz/lake/{t}.parquet'")
def new(): n[0]+=1; return c(['x','y','x','y',f'p{n[0]}'])
# sc: names by type; I=int T=text L=int[] S=text[] LL=int[][] B=bool M=decimal
def pick(sc,t): o=[a for a,k in sc if k==t]; return c(o) if o else None
def put(sc,v,t): return [(a,k) for a,k in sc if a!=v]+[(v,t)]
def ord1(): return c(["","","","'DESC'","'ASC'","'DESC', 'NULLS FIRST'","'ASC', 'NULLS FIRST'","'DESC', 'NULLS LAST'"])
def srt(l):
    o=ord1(); return f"list_sort({l}{', '+o if o else ''})"
def I(sc,d):
    if d>0 and R.random()<.2:
        l=L(sc,d-1); m=S(sc,d-1)
        return c([f'list_sum({l})::bigint',f'list_min({l})',f'list_max({l})',f'list_count({c([l,m])})',f'list_first({l})',f'list_last({l})',f'list_any_value({l})',f'list_position({l}, {I(sc,0)})',f'list_unique({c([l,m])})',f'cast(round(list_avg({l})) as bigint)',f"list_aggregate({l}, '{c(['max','min','count'])}')",f'cast(list_var_pop({l}) as bigint)'])
    r=R.random(); v=pick(sc,'I')
    if d<=0 or r<.35: return v if v and R.random()<.85 else c(['1::bigint','2::bigint','0::bigint','7::bigint','null::bigint'])
    if r<.5: return f'({I(sc,d-1)} {c("+-")} {I(sc,d-1)})'
    if r<.55: return f'({I(sc,d-1)} % 5)'
    if r<.62: return f'coalesce({I(sc,d-1)}, {I(sc,0)})'
    if r<.7: return f'case when {B(sc,d-1)} then {I(sc,d-1)} else {I(sc,d-1)} end'
    if r<.76: return f'len({L(sc,d-1)})'
    if r<.8: return f'length({T(sc,d-1)})'
    if r<.85: return f'({L(sc,d-1)})[{c([1,2,-1])}]'
    return red(sc,d,'I')
def T(sc,d):
    if d>0 and R.random()<.12:
        m=S(sc,d-1); return c([f"list_string_agg({m})",f"array_to_string({c([m,L(sc,d-1)])}, '-')",f'list_max({m})',f'list_min({m})',f'list_last({m})'])
    r=R.random(); v=pick(sc,'T')
    if d<=0 or r<.45: return v if v and R.random()<.9 else c(["'a'","'bc'","''"])
    if r<.6: return f'({T(sc,d-1)} || {T(sc,d-1)})'
    if r<.7: return f'upper({T(sc,d-1)})'
    if r<.8: return f'cast({I(sc,d-1)} as varchar)'
    if r<.9: return f"coalesce({T(sc,d-1)}, 'none')"
    return red(sc,d,'T')
def B(sc,d):
    if d>0 and R.random()<.12:
        k=c([L,S]); return f'{c(["list_has_any","list_has_all"])}({k(sc,d-1)}, {k(sc,d-1)})'
    r=R.random()
    if d>0 and r<.2: return f'({B(sc,d-1)} {c(["and","or"])} {B(sc,d-1)})'
    if r<.6: return f'({I(sc,d-1)} {c(["<",">","=","<>","is not distinct from"])} {I(sc,d-1)})'
    if r<.75: return f'({T(sc,d-1)} {c(["<",">=","=","<>"])} {T(sc,d-1)})'
    if r<.85: return f'({c([I,T])(sc,d-1)} is {c(["","not "])}null)'
    if r<.93: return f'list_contains({L(sc,d-1)}, {I(sc,0)})'
    return f"({T(sc,d-1)} like 'a%')"
KIND={'L':'I','S':'T','LL':'L'}
def V(k,sc,d): return {'I':I,'T':T,'B':B,'L':L,'S':S}[k](sc,d)
def red(sc,d,k):
    src='L' if k=='I' and R.random()<.8 else 'S' if k=='T' and R.random()<.8 else c(['L','S'])
    a,x=f'a{n[0]}',new(); n[0]+=1; s2=put(put(sc,a,k),x,KIND[src]); ps=f'{a}, {x}'
    if R.random()<.4: i=f'i{n[0]}'; s2=put(s2,i,'I'); ps+=f', {i}'
    l=V(src,sc,d-1)
    body=V(k,s2,min(d-1,1)) if k=='I' or R.random()<.5 else (f'({a} || {x})' if KIND[src]=='T' else f'({a} || cast({x} as varchar))')
    if KIND[src]!=k or R.random()<.5: return f'list_reduce({l}, lambda {ps}: {body}, {V(k,sc,0)})'
    # an empty list is an error there
    return f"list_reduce(list_prepend({V(k,sc,0)}, {l}), lambda {ps}: {body})"
def lst(sc,d,k):
    if d>0 and R.random()<.2:
        l=lst(sc,d-1,k)
        r=[srt(l),f'list_reverse_sort({l})',f'list_sort(list_distinct({l}))',f'list_sort(list_intersect({l}, {lst(sc,d-1,k)}))',f'list_resize({l}, {R.randint(0,6)})',f'list_resize({l}, {R.randint(0,6)}, {V(KIND[k],sc,0)})',f'array_pop_back({l})',f'array_pop_front({l})',f'repeat({l}, {R.randint(0,3)})',f'list_select({l}, [2, 1, 9])',f'list_where({l}, [true, false, true])']
        if k=='L': r.append(f'list_grade_up({l})')
        return c(r)
    e=KIND[k]; r=R.random(); v=pick(sc,k)
    if d<=0 or r<.3:
        if v and R.random()<.9: return v
        return '['+', '.join(V(e,sc,0) for _ in range(R.randint(1,3)))+']'
    x=new(); src=c(['L','S']) if r<.7 else k; s2=put(sc,x,KIND[src]); ps=x
    if R.random()<.4: i=f'i{n[0]}'; n[0]+=1; s2=put(s2,i,'I'); ps+=f', {i}'
    l=V(src,sc,d-1)
    if r<.55: return f'{c(["list_transform","list_apply"])}({l}, lambda {ps}: {V(e,s2,d-1)})'
    if r<.7: return f'[{V(e,s2,d-1)} for {ps} in {l}'+(f' if {B(s2,d-1)}' if R.random()<.6 else '')+']'
    if r<.9: return f'list_filter({l}, lambda {ps}: {B(s2,d-1)})'
    if r<.95: return f'({l})[2:]'
    return f'({l} || {V(k,sc,0)})'
def L(sc,d): return lst(sc,d,'L')
def S(sc,d): return lst(sc,d,'S')
def query():
    n[0]=0; r=R.random()
    if r<.35:
        rows=','.join('(%d::bigint, %s, %s::bigint[], %s::varchar[])'%(i,c(["'a'","'bb'","null"]),c(['null','[]','[1,2]','[3,null,5]','[7]']),c(['null','[]',"['a','b']","['abc',null,'']"])) for i in range(R.randint(1,5)))
        f=f'(values {rows}) t(k, s, l, w)'
    elif r<.75: f=f"(select id k, s, case when id % 7 = 0 then null when id % 5 = 0 then [] else [k::bigint, g::bigint, id::bigint][:id % 4] end l, case when id % 6 = 0 then null else [s, upper(s)] end w from {c(['t1','t2','t3','t5'])} where id % {c([1,1,3])} = 0) t"
    elif r<.9: f=f"(select id % {c([1,3,50])} k, max(s) s, list(k::bigint order by id) l, list(s order by id) w from {c(['t1','t2','t3'])} group by 1) t"
    else: f='(select * from (values (1::bigint)) a(k), (values (null::varchar)) b(s), (values ([1::bigint,2])) d(l), (values ([\'q\'])) e(w)) t'
    sc=[('t.k','I'),('t.s','T'),('t.l','L'),('t.w','S')]; big='group by' in f; d=2 if big else 3
    def e(): return V(c(['L','L','S','I','T','B']),sc,d)
    q=R.random()
    if q<.6: return f'select k, {", ".join(e() for _ in range(R.randint(1,2)))} from {f}'+(f' where {B(sc,2)}' if R.random()<.3 else '')
    if q<.7: return f'select {L(sc,2)} g, count(*) from {f} group by 1'
    if q<.8: return f'select k % 3, sum({I(sc,2)}), count({L(sc,2)}) from {f} group by 1'
    if q<.9: return f'select k, u from (select k, unnest({L(sc,2)}) u from {f}) z'
    return f'select t.k, o.k from {f} join (values (1::bigint),(2)) o(k) on {B(sc+[("o.k","I")],2)} where t.k < 50'
Q=[query() for _ in range(N)]
def ask(s):
    try: r=subprocess.run([sys.argv[1],*sys.argv[4:],'--warehouse',f'{TESTS}/fuzz/lake',s],env={},capture_output=True,text=True,timeout=60)
    except subprocess.TimeoutExpired: return s,'TIMEOUT'
    return s,('ERR '+r.stderr.strip()[:300] if r.returncode else list(csv.reader(io.StringIO(r.stdout)))[1:])
import collections,threading
bad=ref=err=both=0; csv.field_size_limit(1<<30); why=collections.Counter()
with cf.ThreadPoolExecutor(4) as ex:
    for s,g in ex.map(ask,Q):
        try:
            w=[['NULL' if x is None else x for x in y] for y in con.execute(f'select columns(*)::varchar from ({s}) limit 200000').fetchall()]
        except Exception as e:
            err+=1; why[str(e)[:90]]+=1; continue
        if isinstance(g,str) and 'not supported' in g: ref+=1; print('REF',g[:120],'\n   ',s) if ref<4 else 0; continue
        if isinstance(g,str) or sorted(g)!=sorted(w):
            bad+=1
            if bad<9:
                print('DIFF',s[:1500])
                if isinstance(g,str): print('   ',g)
                else:
                    x=[r for r in sorted(g) if r not in w][:2]; y=[r for r in sorted(w) if r not in g][:2]; print('   ',str(x)[:300],'\n   ',str(y)[:300])
print(N,'queries',bad,'different',ref,'refused',err,'DuckDB errors',why.most_common(4))
sys.exit(bool(bad))
