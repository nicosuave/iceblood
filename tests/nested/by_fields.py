# random queries that group by structs or want the greatest or least one, against DuckDB: by_fields.py BIN N SEED [iceblood options]
# Reads the tables of ../sql-compare/fuzz.py, as gathers.py does.
from place import TESTS
import sys,random,subprocess,csv,io,duckdb,concurrent.futures as cf
R=random.Random(int(sys.argv[3])); N=int(sys.argv[2]); c=R.choice
con=duckdb.connect(); con.execute('set threads=2')
for t in ('t1','t2','t3','t4','t5'): con.execute(f"create table {t} as select * from '{TESTS}/fuzz/lake/{t}.parquet'")
VALS=['k','g','d','ts','m','x','s','b','id % 7','id % 300','k + g','lower(s)','year(d)','null::int','3',"'c'",'x * 2','[k, g]','case when b then k end']
def struct(most=3):
    vs=R.sample(VALS,R.randint(1,most))
    if R.random()<.12: vs[R.randrange(len(vs))]=c(["{'u': k, 'v': s}","{'u': b}"])
    return '{'+', '.join(f"'{n}': {v}" for n,v in zip('pqr',vs))+'}',len(vs)
def other(): return c(['count(*)','sum(k)','min(s)','max(ts)','count(distinct g)','max(id)','count(x)','bool_or(b)','sum(k) filter (b)'])
def query():
    t=c(['t1','t2','t3','t4','t5']); w=c(['','','',' where k > 1',' where id < 40',' where g is not null',' where id < 0'])
    s,n=struct(); f='pqr'[R.randrange(n)]; r=R.random()
    if r<.45:
        ks=[s]+R.sample(['k','g','s','b'],c([0,0,1])); R.shuffle(ks)
        if R.random()<.1: ks.append(struct()[0])
        os=[other() for _ in range(R.randint(0,2))]
        q=f"select {', '.join([f'{k} k{i}' for i,k in enumerate(ks)]+[f'{o} o{i}' for i,o in enumerate(os)])} from {t}{w} group by {', '.join(str(i+1) for i in range(len(ks)))}"
        i=ks.index(s); z=R.random()
        if z<.5: return q+c(['','',' having count(*) > 1'])
        if z<.65: return f"select k{i}.{f}, count(*) from ({q}) group by 1"
        if z<.75: return f"select k{i} from ({q}) where k{i}.{f} is not null"
        if z<.85: return f"select k{i} from ({q}) order by k{i} limit 9"
        return f"select a.k{i} from ({q}) a join ({q}) b on a.k{i} = b.k{i}"
    if r<.5: return f"select distinct {s} from {t}{w}"
    if r<.55: return f"select count(distinct {s}) from {t}{w}"
    g=c(['max','max','min']); a=f"{g}({s}){c(['']*5+[' filter (k > 2)'])}"
    if r<.72: return f"select {a} a{c(['','','',', count(*)',f', {g}({s}).{f}'])} from {t}{w}"
    k=c(['k','g','s','b','d','x','id % 7','id % 300','k, b','s, g',struct(2)[0]])
    by=k if k.startswith('{') or R.random()<.8 else f'rollup({k})'
    if by==k and R.random()<.25: return f"select {k}, {g}(z) a, ({g}(z)).{f} from (select *, {s} z from {t}{w}) group by {k}"
    return f"select {k}, {a} a{c(['','','',', count(*)',f', ({g}({s})).{f}'])} from {t}{w} group by {by}"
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
sys.exit(bad>0)
