# eqtext.py BIN [SEED [N]]: equality deletes on text and integer columns with dictionaries, together with filters on the same columns, which
# the query may not select. Checked against DuckDB. Reads through the simulated store, as eqbyt.py does.
import sys; sys.path.insert(0,__import__('os').path.dirname(__import__('os').path.abspath(__file__))+'/../nested'); from fx import *
import random,subprocess,duckdb
from concurrent.futures import ThreadPoolExecutor
from pyiceberg.schema import Schema
from pyiceberg.types import *
rnd=random.Random(int(sys.argv[2]) if len(sys.argv)>2 else 1); N=int(sys.argv[3]) if len(sys.argv)>3 else 150; con=duckdb.connect()
sch=Schema(NestedField(1,'id',LongType()),NestedField(2,'s',StringType()),NestedField(3,'t',StringType()),NestedField(4,'k',LongType()))
A=pa.schema([('id',pa.int64()),('s',pa.string()),('t',pa.string()),('k',pa.int64())])
n=30000; S=['']+[f's{i}' for i in range(11)]; T=[f't{i}' for i in range(90)]; K=[i*i*1000 for i in range(40)]
nn=lambda P,p:[None if rnd.random()<p else rnd.choice(P) for _ in range(n)]
TABLES={'eqt':(['s','t'],['t'],['k'],['s','k']),'eqs':(['s'],),'eqk':(['k'],),'eqst':(['s','t'],)}
for table,sets in TABLES.items():
    shutil.rmtree(R+'wh/'+table,ignore_errors=True); tb=cat.create_table('d.'+table,schema=sch,location='s3://wh/'+table); parts=[]
    for f in range(2):
        parts.append(pa.table([pa.array(range(f*n,f*n+n),pa.int64()),pa.array(nn(S,0 if f else .1),pa.string()),pa.array(nn(T,0),pa.string()),pa.array(nn(K,0 if f else .1),pa.int64())],schema=A)); tb.append(parts[-1])
    con.register('t0',pa.concat_tables(parts)); tb=cat.load_table('d.'+table); w=Work(tb); gone=[]
    for cols in sets:
        fids=[{'s':2,'t':3,'k':4}[c] for c in cols]; ty=[pa.int64() if c=='k' else pa.string() for c in cols]; pool={'s':S,'t':T,'k':K}
        m={('s','t'):150,('t',):8,('k',):4,('s','k'):60,('s',):3}[tuple(cols)]; vals=sorted({tuple(rnd.choice(pool[c]) for c in cols) for _ in range(m)})
        d=pa.table([pa.array([v[i] for v in vals],ty[i]) for i in range(len(cols))],schema=ids(cols,ty,fids)); name='d_'+table+'_'.join(cols); con.register(name,d)
        q,sz=w.put(f'eq-{name}.parquet',d); w.commit([w.dele(DataFileContent.EQUALITY_DELETES,q,sz,len(vals),Record(),equality_ids=fids)])
        gone.append('not exists (from '+name+' d where '+' and '.join(f'd.{c} is not distinct from t0.{c}' for c in cols)+')')
    w.finish(); con.execute(f'create table {table} as select * from t0 where '+' and '.join(gone))
def some(P): return ', '.join(repr(x) for x in rnd.sample(P,rnd.choice([1,1,2,5])))
def atom(): return rnd.choice([lambda:f's in ({some(S)})',lambda:f's in ({some(S)})',lambda:f't in ({some(T)})',lambda:f't in ({some(T)})',lambda:f'k in ({some(K)})',lambda:"s <> ''",lambda:"s <> ''",lambda:f'k < {rnd.choice(K)}',lambda:f'id % 9 < {rnd.randrange(1,9)}'])()
def query(): return 'select '+rnd.choice(['count(*), sum(id)','count(*), min(s), max(s)','count(*), min(t), sum(k)','count(*), sum(k)','count(*), sum(length(s))','count(*), sum(length(t)), count(s)','count(*)'])+f' from {rnd.choice(list(TABLES))} where '+' and '.join(atom() for _ in range(rnd.choice([1,1,2,3])))
qs=[query() for _ in range(N)]; S3=store()
def ours(q): return subprocess.run([sys.argv[1],'--folder','s3://wh',q],env=S3,capture_output=True,text=True,timeout=60)
bad=0
with ThreadPoolExecutor(4) as pool:
    for q,r in zip(qs,pool.map(ours,qs)):
        want=','.join('NULL' if v is None else str(v) for v in con.execute(q).fetchone()); got=(r.stdout.split('\n')+['',''])[1].replace('""','') if r.returncode==0 else r.stderr[:300]
        if got!=want: bad+=1; print('DIFFERENT',q,got,want,flush=True)
print(f'{N} queries, {bad} different'); sys.exit(bad>0)
