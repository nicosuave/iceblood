# random queries over the lists that a grouping makes, against DuckDB: grouped.py BIN N SEED [iceblood options]
# Reads the tables of ../sql-compare/fuzz.py, as gathers.py does.
from place import TESTS
import sys,random,subprocess,csv,io,duckdb,concurrent.futures as cf
R=random.Random(int(sys.argv[3])); N=int(sys.argv[2]); c=R.choice
con=duckdb.connect(); con.execute('set threads=2')
for t in ('t1','t2','t3','t4','t5'): con.execute(f"create table {t} as select * from '{TESTS}/fuzz/lake/{t}.parquet'")
VALS=['k','g','d','ts','m','x','s','b','id']; KEYS=['k','g','d','s','b','id % 7','id % 300','year(d)']
SAME={'k':'2','g':'3','id':'17','s':"'b'",'d':"date '2020-01-05'",'b':'true'}
def how(): return c(['',' desc'])+c(['','',' nulls first',' nulls last'])
def flt(): return c(['']*4+[' filter (k > 2)',' filter (where b)',' filter (where s is null)',' filter (where id % 5 = 0)',' filter (where false)'])
ORDER=''
def alist():
    'a list, and what it is of: a column or a struct of some'
    r=R.random(); v=c(VALS)
    if r<.55: return f'list({v} order by {ORDER}){flt()}',v
    if r<.7: return f'list(distinct {v} order by {v}{how()}){flt()}',v
    vs=R.sample(VALS,R.randint(1,3))
    return "list({%s} order by %s)%s"%(', '.join(f"'{n}': {x}" for n,x in zip('pqr',vs)),ORDER,flt()),vs
def other(): return c(['count(*)','sum(k)','min(s)','max(ts)','count(distinct g)','sum(m)','count(s)','bool_or(b)','sum(k) filter (b)','min(d)','any_value(k order by id)','string_agg(s, \'/\' order by id)'])
def use(l,of):
    'something about the list `l`'
    i=c([1,2,3,-1,9]); r=R.random()
    if r<.15: return f'len({l})'
    if r<.22: return l
    if r<.27: return f'{l} is null'
    if isinstance(of,list):
        p='pqr'[R.randrange(len(of))]; x=f'{l}[{i}].{p}'
        return c([x,x,f'{l}[{i}]',f'list_transform({l}, lambda e: e.{p})',f'len(list_filter({l}, lambda e: e.{p} is not null))',f'{l}[2:]'])
    o=[f'{l}[{i}]',f'{l}[{i}]',f'{l}[{c([1,2])}:{c([2,4,-2])}]',f'{l} || {l}',f'list_zip({l}, {l})[{i}]',f'list_distinct({l}) is null',f'len(list_filter({l}, lambda e: e is not null))',f'list_transform({l}, lambda e: e is null)',f'max({l}[{i}]) over ()']
    if of in SAME: o+=[f'list_contains({l}, {SAME[of]})',f'list_filter({l}, lambda e: e <> {SAME[of]})',f'coalesce({l}[{i}], {SAME[of]})']
    if of in ('k','g','id'): o+=[f'list_transform({l}, lambda e: e * 2 + 1)',f'list_filter({l}, lambda e: e > len({l}))',f'list_sum({l})',f'list_reduce({l}, lambda a, e: coalesce(a, 0) + coalesce(e, 0), 0)']
    if of=='s': o+=[f'list_transform({l}, lambda e: upper(e))',f"array_to_string({l}, '-')"]
    return c(o)
def query():
    global ORDER
    ORDER=c(['id','id desc','id',f'{c(VALS[:-1])}{how()}, id'])
    ks=R.sample(KEYS,R.randint(1,2)); ls=[alist() for _ in range(R.randint(1,2))]; os=[other() for _ in range(c([0,0,0,1,2]))]
    w=c(['','',' where k > 1',' where id < 40',' where g is not null',' where id < 0'])
    inner=f"select {', '.join([f'{k} k{i}' for i,k in enumerate(ks)]+[f'{l} l{i}' for i,(l,_) in enumerate(ls)]+[f'{o} o{i}' for i,o in enumerate(os)])} from {c(['t1','t2','t3','t4','t5'])}{w} group by {', '.join(ks)}{c(['','','',' having count(*) > 1',f' having len({ls[0][0]}) > 2'])}"
    names=[f'k{i}' for i in range(len(ks))]+[f'o{i}' for i in range(len(os))]
    its=names+[use(f'l{i}',o) for i,(_,o) in enumerate(ls) for _ in range(R.randint(1,2))]
    r=R.random()
    if r<.15: return inner
    if r<.55:
        w=c(['','','',' where k0 is not null',' where len(l0) > 1',' where l0[1] is not null'])
        return f"select {', '.join(its)} from ({inner}){w}"
    if r<.7: return f"select {', '.join(names)}, unnest(l0) u from ({inner})"
    if r<.76: return f"select k0, u from ({inner}) q, unnest(q.l0) as x(u)"
    if r<.82: return f"with q as ({inner}) select a.k0, {use('a.l0',ls[0][1])} from q a join q b on a.k0 = b.k0 where len(b.l0) > 1"
    if r<.87: return f"select l0, count(*) from ({inner}) group by l0"
    if r<.91: return f"select l0 from ({inner}) order by l0 limit 5000"
    if r<.95: return f"select k0, l0 from ({inner}) union all select k0, l0 from ({inner}) where k0 is null"
    return f"select sum(len(l0)), count(l0), max(len(l0)) from ({inner})"
Q=[query() for _ in range(N)]
def ask(s):
    try: r=subprocess.run([sys.argv[1],*sys.argv[4:],'--folder',f'{TESTS}/fuzz/lake',s],env={},capture_output=True,text=True,timeout=90)
    except subprocess.TimeoutExpired: return s,'TIMEOUT'
    return s,('ERR '+r.stderr.strip()[:300] if r.returncode else list(csv.reader(io.StringIO(r.stdout)))[1:])
bad=err=0
csv.field_size_limit(1<<30)
with cf.ThreadPoolExecutor(4) as ex:
    for s,g in ex.map(ask,Q):
        try: w=[['NULL' if x is None else x for x in y] for y in con.execute(f'select columns(*)::varchar from ({s})').fetchall()]
        except Exception as e:
            err+=1
            if err<4: print('DUCK',s,str(e)[:200])
            continue
        if isinstance(g,str) or sorted(g)!=sorted(w):
            bad+=1
            if bad<9:
                print('DIFF',s)
                if isinstance(g,str): print('   ',g)
                else: print('   ',str([r for r in sorted(g) if r not in w][:2])[:400],'\n   ',str([r for r in sorted(w) if r not in g][:2])[:400])
print(N,'queries',bad,'different',err,'DuckDB errors')
sys.exit(bool(bad))
