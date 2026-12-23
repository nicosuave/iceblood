"""Filters on what is in lists and maps, which skip row groups and pages by the bounds of the elements.

    python3 tests/nested/inner.py BINARY QUERIES SEED

Compares answers with DuckDB, and bytes with the same query `--without skip`: a skip that never happens gives right answers too.
"""
import os,random,re,subprocess,sys,tempfile
import duckdb,pyarrow.parquet as pq

BIN,NQ,SEED=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); rnd=random.Random(SEED); con=duckdb.connect()
top=tempfile.mkdtemp(prefix='iceblood-inner-'); N=rnd.choice([3000,40000]); bad=0; less=full=0

def nullable(x,k,m): return f'case when {k} % {m} = 0 then null else {x} end'
files=[]
for i in range(3):
    # How closely the elements follow the order of the rows decides how much can be skipped.
    v=rnd.choice(['i','i // 7','i + (i * 7919) % 50',f'(i * 7919) % {N}']); a,b,c=(rnd.choice([3,7,50,10**9]) for _ in range(3))
    q=f"""select i k, {nullable(f'case when i % {rnd.choice([5,60])} = 1 then [] else [{v}, {nullable(v+" + 5","i",b)}, {v} - 3] end','i',a)} l,
      map(['a','k'],[{v}, {nullable(v+" * 2","i",b)}]) m, [{{'x': {v}, 'y': 't' || lpad(({v})::varchar, 8, '0'), 'z': [{v}]}}, {{'x': null, 'y': 'u', 'z': null}}] s,
      [({v}) / 2.0::double, {nullable("'nan'::double","i",c)}] d, [date '2000-01-01' + (({v}) // 100)::int] dd, [(({v}) / 100)::decimal(12,2)] dc, [timestamp '2020-01-01' + to_seconds({v})] ts, [({v}) % 2 = 0] f
      from range({N}) t(i)"""
    path=os.path.join(top,f'f{i}.parquet')
    pq.write_table(con.execute(q).to_arrow_table() if hasattr(con.execute('select 1'),'to_arrow_table') else con.execute(q).fetch_arrow_table(),path,write_page_index=rnd.random()<.8,
        row_group_size=rnd.choice([N,N//4,1000]),data_page_size=rnd.choice([1000,20000,1<<20]),use_dictionary=rnd.random()<.5,data_page_version=rnd.choice(['1.0','2.0']))
    # As a table: DuckDB 2.0.1 goes by a file's bounds of doubles in lists even where there are NaNs, which those leave out.
    con.execute(f"create table t{i} as select * from '{path}'"); files.append(path)

def one():
    x=rnd.choice([rnd.randrange(N),rnd.randrange(-5,N*2),N//2]); i=rnd.choice([1,1,2,3,-1,4]); y=x+rnd.choice([0,3,100])
    op=rnd.choice(['=','<','<=','>','>=','<>'])
    return rnd.choice([f'list_contains(l, {x})',f'l[{i}] {op} {x}',f'l[{i}] between {x} and {y}',f'l[{i}] in ({x}, {y}, {x+9})',f"m['{rnd.choice('akz')}'] {op} {x}",f"map_contains(m, '{rnd.choice('akz')}')",
        f's[{rnd.choice([1,2])}].x {op} {x}',f"s[1].y {op} 't{x:08d}'",f"s[1].y like 't{str(max(x,0)).zfill(8)[:5]}%'",f's[1].z[1] = {x}',f'd[{i}] {op} {x/2}',f'list_contains(d, {x/2}::double)',
        f"dd[1] {op} date '2000-01-01' + {x//100}",f'dc[1] {op} {x/100:.2f}',f"ts[1] {op} timestamp '2020-01-01' + to_seconds({x})",f'f[1] = {rnd.choice(["true","false"])}',f'l[{i}] is null',f'l[{i}] is not null',
        f'coalesce(l[{i}], {x}) = {x}',f'l[{i}] + 1 = {x}',f'l[{i}] = l[1]',f'list_contains(l, k)',f"s[{i}].y is null or s[1].y = 't{x:08d}'",f'len(l) = {rnd.randrange(4)}',f'k {op} {x}',f'l[k % 3] = {x}',f"list_contains(map_keys(m), 'k')"])
def cond(n=0):
    r=rnd.random()
    if n<2 and r<.25: return f'({cond(n+1)} and {cond(n+1)})'
    if n<2 and r<.45: return f'({cond(n+1)} or {cond(n+1)})'
    if r<.53: return f'not ({one()})'
    return one()

def run(q,*more):
    r=subprocess.run([BIN,'--no-init','--folder',top,'--stats',*more,q],capture_output=True,text=True)
    n=re.search(r'bytes_read: (\d+)',r.stdout+r.stderr)
    return (r.stdout.split('\n')[1] if r.returncode==0 else 'ERR '+r.stderr[:200]),int(n[1]) if n else 0
for _ in range(NQ):
    i=rnd.randrange(3); w=cond(); q=f"select {rnd.choice(['count(*), sum(k)','count(*), sum(k), sum(len(l)), max(s[1].y)'])} from "; mine=f"{q} t{i} where {w}"; q+=f"'{files[i]}' where {w}"
    try: want=','.join('NULL' if x is None else str(x) for x in con.execute(mine).fetchone())
    except Exception as e: want='ERR '+str(e)[:200]
    got,n=run(q); _,all_of=run(q,'--without','skip')
    less+=n; full+=all_of
    if got!=want and not (got[:3]==want[:3]=='ERR'):
        bad+=1
        if bad<6: print('BAD',q,'\n  want',want,'\n  got ',got)
print(NQ,'queries',bad,'wrong; read',less,'of',full,'bytes')
if bad==0 and NQ>=50 and less>full*.98: print('nothing was skipped'); bad=1
if not bad:
    for f in files: os.remove(f)
    os.rmdir(top)
sys.exit(bad>0)
