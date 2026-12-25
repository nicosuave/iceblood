# holding.py BIN [SEED [N]]: LIKE, contains and other filters over random Parquet files of strings, against DuckDB. The strings are plain, in
# dictionaries, DELTA_LENGTH_BYTE_ARRAY or DELTA_BYTE_ARRAY, with nulls, empty ones, wildcards, line breaks and letters of several bytes.
# The long files are those where the scan gives up on a search that nearly every row passes.
import os,random,subprocess,sys,tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb,pyarrow as pa,pyarrow.parquet as pq
BIN=sys.argv[1]; rnd=random.Random(int(sys.argv[2]) if len(sys.argv)>2 else 1); N=int(sys.argv[3]) if len(sys.argv)>3 else 300
WORDS=['a','b','ab','ba','google','Google','goo','gle','.google.','%','_','\\','\n','é','日本','x'*40,'http://','?',' ','\0']
def text(): return ''.join(rnd.choice(WORDS) for _ in range(rnd.choice([0,1,2,3,5,12,12 if rnd.random()<.99 else 3000])))
def column(n):
    few=[text() for _ in range(rnd.choice([1,3,50,3000]))]; pool=rnd.random()<.6; nulls=rnd.choice([0,0,.1,.9]); same=rnd.random()<.2
    out=[None if rnd.random()<nulls else rnd.choice(few) if pool else text() for _ in range(n)]
    return sorted(out,key=lambda x:(x is None,x)) if same else out
def write(path):
    n=rnd.choice([1,500,5000,5000,20000,20000,200000]); t=pa.table({'id':pa.array(range(n),pa.int64()),'k':pa.array([rnd.randrange(9) for _ in range(n)],pa.int64()),'s':pa.array(column(n),pa.string()),'t':pa.array(column(n),pa.string())})
    kind=rnd.choice(['dict','PLAIN','DELTA_LENGTH_BYTE_ARRAY','DELTA_BYTE_ARRAY']); how={'use_dictionary':True,'dictionary_pagesize_limit':rnd.choice([300,20000,1<<20])} if kind=='dict' else {'use_dictionary':False,'column_encoding':{'s':kind,'t':kind}}
    pq.write_table(t,path,compression=rnd.choice(['none','snappy','zstd','lz4']),row_group_size=rnd.choice([700,4096,100000]),data_page_size=rnd.choice([200,5000,1<<20]),data_page_version=rnd.choice(['1.0','2.0']),write_page_index=rnd.random()<.5,**how)
quote=lambda x:"'"+x.replace("'","''")+"'"
def part():
    x=''.join(rnd.choice([w for w in WORDS if w!='\0']) for _ in range(rnd.choice([1,1,2,3])))
    return x if rnd.random()<.7 or len(x)<3 else x[1:-1]
def atom(c):
    p=part(); q=part()
    like=lambda x:f"{c} {rnd.choice(['LIKE','LIKE','LIKE','LIKE','NOT LIKE','ILIKE'])} {quote(x)}"
    return rnd.choice([lambda:like(f'%{p}%'),lambda:like(f'%{p}%'),lambda:like(f'%{p}%{q}%'),lambda:like(p+'%'),lambda:like('%'+p),lambda:like(p),
        lambda:f"{c} LIKE {quote('%'+p.replace('!','!!').replace('%','!%').replace('_','!_')+'%')} ESCAPE '!'",lambda:f'contains({c}, {quote(p)})',lambda:f"{c} <> ''",lambda:f'{c} IS NOT NULL',lambda:f'({like("%"+p+"%")} OR {like("%"+q+"%")})',lambda:f'k < {rnd.randrange(1,9)}',lambda:f'{c} = {quote(p)}'])()
def query(t):
    if rnd.random()<.4:
        # The first strings in an order, where the scan leaves out the ones past the last that is kept.
        c=rnd.choice('st'); w=' AND '.join(atom(rnd.choice('sst')) for _ in range(rnd.choice([1,1,2]))); o=c+rnd.choice(['',' DESC',' NULLS FIRST',' DESC NULLS LAST']); n=rnd.choice([1,5,20,300])
        return rnd.choice([f'SELECT {c} FROM {t} WHERE {w} ORDER BY {o} LIMIT {n}',f'SELECT {c} FROM {t} ORDER BY {o} LIMIT {n}',f'SELECT {c}, id FROM {t} WHERE {w} ORDER BY {o}, id LIMIT {n}',f'SELECT DISTINCT {c} FROM {t} WHERE {w} ORDER BY {o} LIMIT {n}',f'SELECT {c}, count(*) FROM {t} WHERE {w} GROUP BY {c} ORDER BY {o} LIMIT {n}'])
    if rnd.random()<.3:
        # Only the lengths of `s`, which the scan then counts without a copy of the string.
        w=' AND '.join(rnd.choice([lambda:"s <> ''",lambda:"s = ''",lambda:'s IS NOT NULL',lambda:'s IS NULL',lambda:f'length(s) {rnd.choice(["<",">","=","<>"])} {rnd.randrange(12)}',lambda:atom('t'),lambda:'true'])() for _ in range(rnd.choice([1,1,2])))
        return rnd.choice([f'SELECT k, count(*), sum(length(s)), max(length(s)) FROM {t} WHERE {w} GROUP BY k ORDER BY k',f'SELECT count(*), count(s), sum(length(s)), count(*) FILTER (WHERE s <> \'\') FROM {t} WHERE {w}',f'SELECT length(s) AS n, count(*), min(t), sum(id) FROM {t} WHERE {w} GROUP BY n ORDER BY n LIMIT 9',f'SELECT sum(length(s)), sum(strlen(s)), min(s) FROM {t} WHERE {w}'])
    w=' AND '.join(atom(rnd.choice('sst')) for _ in range(rnd.choice([1,1,2,3])))
    return rnd.choice([f'SELECT count(*), sum(id) FROM {t} WHERE {w}',f'SELECT count(*), min(s), max(t) FROM {t} WHERE {w}',f'SELECT k, count(*), min(t), sum(length(s)) FROM {t} WHERE {w} GROUP BY k ORDER BY k',
        f'SELECT s, count(*) AS c, min(id) FROM {t} WHERE {w} GROUP BY s ORDER BY c DESC, min(id) LIMIT 5',f'SELECT id, s, t FROM {t} WHERE {w} ORDER BY id LIMIT 7',f'SELECT s, t FROM {t} WHERE {w} ORDER BY s{rnd.choice([""," DESC"," NULLS FIRST"])}, t LIMIT 7',f'SELECT count(*) FROM {t} WHERE {w} AND s IN (SELECT t FROM {t} WHERE k = 1)'])
with tempfile.TemporaryDirectory() as dir:
    tables=[f"read_parquet('{dir}/{i}.parquet')" for i in range(24)]
    for i in range(24): write(f'{dir}/{i}.parquet')
    qs=[query(rnd.choice(tables)) for _ in range(N)]; opts=[rnd.choice([[],[],['--without','text-search']])+['--workers',rnd.choice(['1','4'])] for _ in qs]
    def ours(i):
        # As the length and hex of each value, which no way of quoting can blur.
        return subprocess.run([BIN,'--no-init',*opts[i],show(qs[i])],capture_output=True,text=True,timeout=60,env={**os.environ,'TMPDIR':dir})
    con=duckdb.connect()
    def show(q):
        n=len(con.execute(f'DESCRIBE {q}').fetchall())
        return "SELECT "+" || ',' || ".join(f"coalesce(hex(CAST(c{i} AS VARCHAR)), 'null')" for i in range(n))+f" AS r FROM ({q}) AS q({', '.join(f'c{i}' for i in range(n))}) ORDER BY r"
    shown=[show(q) for q in qs]; show=dict(zip(qs,shown)).__getitem__; bad=some=0
    with ThreadPoolExecutor(4) as pool:
        for q,o,r in zip(qs,opts,pool.map(ours,range(N))):
            want=[x[0] for x in con.execute(show(q)).fetchall()]; got=r.stdout.split('\n')[1:-1] if r.returncode==0 else [r.stderr[:600]]
            got=[x.strip('"') for x in got if not x.startswith('time_us')]; some+=len(want)>0 and want!=['30,null']
            if sorted(got)!=sorted(want): bad+=1; print('DIFFERENT',o,repr(q),got[:3],want[:3],sep='\n  ',flush=True)
print(f'{N} queries, {some} with rows, {bad} different'); sys.exit(bad>0)
