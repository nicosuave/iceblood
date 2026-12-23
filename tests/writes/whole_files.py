"""whole_files.py ICEBLOOD SEED TABLES: DELETEs that take out whole files, which are only looked up in metadata, against DuckDB.
Random tables of several small files that hold runs of each column, with nulls, NaN, texts longer than a bound, and rows deleted before,
in versions 2 and 3, partitioned and not. After every DELETE the count and the rows that are left are compared, and at the end what
PyIceberg reads. Each DELETE is tried first with the data files moved away, which works if none is opened: prints how many did."""
import csv,io,os,random,shutil,subprocess,sys,tempfile
import duckdb
from pyiceberg.table import StaticTable
ICE,SEED,TABLES=os.path.abspath(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3])
rnd=random.Random(SEED); W=tempfile.mkdtemp(prefix='whole-'); con=duckdb.connect(); COLS='id,p,x,f,s,d,b'
def ice(sql,may_fail=False):
    r=subprocess.run([ICE,'--no-init','--folder',W,sql],capture_output=True,text=True)
    if r.returncode:
        if may_fail: return None
        sys.exit(f'{sql}\n{r.stderr}')
    return [l for l in csv.reader(io.StringIO(r.stdout)) if l and not l[0].startswith('time_us')][1:]
def without_files(name,sql):
    data,away=f'{W}/{name}/data',f'{W}/away'; os.rename(data,away); os.mkdir(data); got=ice(sql,True)
    for f in os.listdir(data): os.remove(f'{data}/{f}')
    os.rmdir(data); os.rename(away,data); return got
def same(name,sql):
    got=sorted(map(tuple,ice(f'SELECT id, p, x, f::VARCHAR, s, d::VARCHAR, b FROM {name}')))
    want=sorted(tuple('NULL' if v is None else str(v).lower() if isinstance(v,bool) else str(v) for v in r) for r in con.execute(f'SELECT id, p, x, f::VARCHAR, s, d::VARCHAR, b FROM {name}').fetchall())
    if got!=want: sys.exit(f'WRONG after {sql}: {len(got)} rows, not {len(want)}; {sorted(set(got)^set(want))[:4]} (tables kept in {W})')
def row(i,j):
    """Row i of file j: most columns stay within a stretch of values that belongs to the file."""
    v=[i,j%3,rnd.choice([j*10,j*10+rnd.randrange(8)]),f"{j}.5",f"'{'long ' * 5 if j % 2 else ''}{j:02d}{rnd.choice('ab')}'",f"DATE '2024-01-01' + {j}",rnd.choice(['true','false']) if j%4==0 else 'true']
    if odd[j]=='null' and rnd.random()<.2: v[rnd.randrange(2,7)]='NULL'
    if odd[j]=='nan' and rnd.random()<.2: v[3]="'NaN'"
    return '('+', '.join(map(str,v))+')'
def test():
    j=rnd.randrange(files); t=f"'{'long ' * 5 if j % 2 else ''}{j:02d}{rnd.choice('ab')}'"
    return rnd.choice([f'p = {j%3}',f'p <> {j%3}',f'p IN ({j%3}, 7)',f'x < {j*10}',f'x BETWEEN {j*10} AND {j*10+rnd.choice([0,7,9])}',f'x >= {j*10}',f'f = {j}.5',f'f > {j}.5',f'f < {j}',f'f IS NOT NULL',f'x IS NULL',f'x IS NOT NULL',
        f's < {t}',f's >= {t}',f"s LIKE 'long%'",f"d >= DATE '2024-01-01' + {j}",f"d = DATE '2024-01-01' + {j}",'b','NOT b',f'id % 3 = {j%3}',f'x < (SELECT max(x) FROM {name}) - {j*10}','x = p','true','1 = 1',f'(x < {j*10} OR p = 1)',f'abs(x) < {j*10}'])
asked=blind=0
for k in range(TABLES):
    name=f'w{k}'; files=rnd.randrange(2,12); odd=[rnd.choice(['','','null','nan']) for _ in range(files)]; n=rnd.choice([1,20,200])
    part=rnd.choice(['','','PARTITIONED BY (p)','PARTITIONED BY (truncate(10, x))',"PARTITIONED BY (month(d), p)"]); types='id BIGINT, p INT, x BIGINT, f DOUBLE, s VARCHAR, d DATE, b BOOLEAN'
    ice(f"CREATE TABLE {name} ({types}) {part} WITH ('format-version'='{rnd.choice([2,3])}')"); con.execute(f'CREATE TABLE {name} ({types})')
    for j in range(files):
        sql=f"INSERT INTO {name} VALUES {', '.join(row(j*1000+i,j) for i in range(n))}"; ice(sql); con.execute(sql)
        if rnd.random()<.3: sql=f'DELETE FROM {name} WHERE id % {rnd.randrange(2,9)} = 1'; ice(sql); con.execute(sql)
    same(name,'INSERT')
    for _ in range(rnd.randrange(1,6)):
        sql=f"DELETE FROM {name} WHERE {rnd.choice([' AND ',' AND ',' OR ']).join(test() for _ in range(rnd.choice([1,1,1,2])))}"
        got=without_files(name,sql); want=con.execute(sql).fetchall(); asked+=1; blind+=got is not None and want[0][0]>0; got=got or ice(sql)
        if got!=[[str(want[0][0])]]: sys.exit(f'WRONG count of {sql}: {got}, not {want} (tables kept in {W})')
        same(name,sql)
    v=open(f'{W}/{name}/metadata/version-hint.text').read(); seen=StaticTable.from_metadata(f'{W}/{name}/metadata/v{v}.metadata.json').scan().to_arrow()
    if sorted(seen['id'].to_pylist())!=[r[0] for r in con.execute(f'SELECT id FROM {name} ORDER BY id').fetchall()]: sys.exit(f'WRONG in PyIceberg: {name} (tables kept in {W})')
shutil.rmtree(W); print(asked,'DELETEs, none wrong,',blind,'that found rows without opening a data file')
