"""relisted.py ICEBLOOD SEED N: a session repeats a few queries about a table of 600 files while it writes to it between them: inserts,
deletes, updates and columns that come and go, some of them in transactions. A repeat may use the files that the last one listed only
if the table still has the same data manifests, and one that asks the same columns for other values has to filter them again. Every answer is compared with DuckDB's, which runs the same statements."""
from place import TESTS
import os,random,shutil,subprocess,sys,tempfile,duckdb,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.transforms import IdentityTransform
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(SEED); FILES=600; ROWS=10
W=tempfile.mkdtemp(prefix='relisted-'); at=f'{W}/lake/t'; os.makedirs(f'{at}/data')
cat=SqlCatalog('x',uri=f'sqlite:///{W}/cat.db',warehouse=f'file://{W}/lake'); cat.create_namespace('m')
s=pa.schema([('k',pa.int64()),('p',pa.int32()),('a',pa.int64()),('b',pa.string())])
t=cat.create_table('m.t',s,location=f'file://{at}',properties={'format-version':'2'})
with t.update_spec() as u: u.add_field('p',IdentityTransform(),'p')
paths=[]
for f in range(FILES):
    paths.append(f'{at}/data/{f}.parquet')
    pq.write_table(pa.table([[f*ROWS+j for j in range(ROWS)],[f%7]*ROWS,[(f*31+j)%997 for j in range(ROWS)],[f'v{(f*17+j)%89:03}' for j in range(ROWS)]],schema=s),paths[-1])
t.add_files([f'file://{p}' for p in paths[:400]]); t.add_files([f'file://{p}' for p in paths[400:]])
m=t.metadata_location.replace('file://',''); d=os.path.dirname(m); shutil.copy(m,f'{d}/v1.metadata.json'); open(f'{d}/version-hint.text','w').write('1')
con=duckdb.connect(); con.execute(f"create table t as from read_parquet('{at}/data/*.parquet')")
def moved():
    a=R.randrange(5500); v=R.randrange(900)
    return R.choice([f'select count(*), sum(k), max(b) from t where k between {a} and {a+R.randrange(500)}',f'select count(*), sum(k), max(b) from t where a between {v} and {v+R.randrange(99)}',f'select count(*), sum(k), max(b) from t where p = {R.randrange(7)} and a > {v}'])
some=[f'select count(*), sum(k), max(b) from t where {w}' for w in ('p = 3',f'k between {R.randrange(3000)} and 5000','a < 200',"b = 'v005'",'p = 3 and a > 500')]+['select count(*), sum(a), min(b) from t']
new=[FILES*ROWS]; extra=[False]
def write():
    r=R.random()
    if r<.35:
        n=R.randrange(1,40); k=new[0]; new[0]+=n
        return f"insert into t (k, p, a, b) select x, cast(x % 7 as int), x % 997, 'v' || (x % 89) from range({k}, {k+n}) as r(x)"
    k=R.randrange(new[0]); where=R.choice([f'k between {k} and {k+R.randrange(60)}',f'p = {R.randrange(7)} and a = {R.randrange(997)}',f'k = {k}'])
    if r<.65: return f'delete from t where {where}'
    if r<.9: return f'update t set a = a + 1 where {where}'
    extra[0]=not extra[0]
    return 'alter table t add column extra bigint' if extra[0] else 'alter table t drop column extra'
todo=[]; depth=0
for _ in range(N):
    if R.random()<.75: todo.append(R.choice(some) if R.random()<.6 else moved()); continue
    if depth==0 and R.random()<.15: todo.append('begin'); depth=1
    w=write()
    # Its columns may only change outside of a transaction.
    if depth and w.startswith('alter'): extra[0]=not extra[0]; continue
    todo.append(w)
    if depth and R.random()<.4: todo.append('commit'); depth=0
if depth: todo.append('commit')
r=subprocess.run([B,'--folder',f'{W}/lake','; '.join(todo)],capture_output=True,text=True,timeout=600)
if r.returncode: sys.exit(r.stderr+f'\nBAD {SEED}: {W}')
lines=r.stdout.strip().split('\n'); got=[lines[i+1].split(',') for i,l in enumerate(lines[:-1]) if l.startswith('count')]; bad=k=0
for i,q in enumerate(todo):
    a=con.execute(q)
    if not q.startswith('select'): continue
    want=['NULL' if v is None else str(v) for v in a.fetchone()]; mine=[v or 'NULL' for v in got[k]]; k+=1
    if mine!=want:
        bad+=1
        if bad<5: print('BAD',i,q,want,mine)
print(f'{SEED}: {k} answers, {len(todo)-k} other statements, {bad} bad'); shutil.rmtree(W); sys.exit(bad>0 or k!=len(got))
