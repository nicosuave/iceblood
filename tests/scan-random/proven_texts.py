"""Random filters on texts that the bounds of some or all files prove, or nearly so.

usage: proven_texts.py ICEBLOOD SEED N
Every round writes a few files whose texts share prefixes, longer ones than Iceberg keeps of a bound too, and compares filters
near those prefixes with DuckDB: over plain Parquet, over an Iceberg table, and with --without counts. Ends by checking that a
proven filter reads no column. Needs duckdb, pyarrow and pyiceberg."""
import os,random,re,shutil,subprocess,sys,tempfile
import duckdb,pyarrow as pa
from pyiceberg.catalog.memory import InMemoryCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *
BIN,seed,N=os.path.abspath(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); T=tempfile.mkdtemp(prefix='iceblood-proven-')
S=Schema(NestedField(1,'id',LongType()),NestedField(2,'s',StringType()),NestedField(3,'t',StringType())); A=S.as_arrow()
STARTS=['','a','ab','abc','b','é','éa','日本','https://example.org/','https://example.org/a','https://example.org/b','ab%','a_','\U0010ffff','z\x7f']
ENDS=['','','0','1','zz','é','\U0010ffff','/page','%','_','longer than a bound is kept']
def text(from_=STARTS): return R.choice(from_)+R.choice(ENDS)
def quoted(x): return "'"+x.replace("'","''")+"'"
def column(n):
    mine=R.sample(STARTS,R.choice([1,1,2,3])); v=[text(mine) for _ in range(n)]
    return [None if R.random()<.1 else x for x in v] if R.random()<.15 else v
def near(v):
    x=R.choice([y for y in v if y is not None] or ['']); return x[:R.randrange(len(x)+1)] if R.random()<.7 else text()
def ask(c,v,d=0):
    k=R.randrange(11 if d<2 else 8); x=near(v); q=quoted(x)
    if k==0: return f'{c} {R.choice(["<","<=",">",">=","=","<>"])} {q}'
    if k==1: return f'{c} >= {q}'
    if k==2: return f'starts_with({c},{q})'
    if k==3: return f"{c} {R.choice(['','not '])}like {quoted(x+'%')}"
    if k==4: return f"{c} {R.choice(['','not '])}in ({','.join(quoted(near(v)) for _ in range(R.randrange(1,4)))}{R.choice(['','','',',null'])})"
    if k==5: return f"{c} is {R.choice(['','not '])}distinct from {q}"
    if k==6: return R.choice([f"{c} ilike {quoted(x+'%')}",f"{c} like {quoted(x+'%'+R.choice(ENDS))}",f"{c} like {quoted(x+'_%')}",f"substring({c},1,2) = {quoted(x[:2])}",f"{c} <> null",f"{q} <= {c}"])
    if k==7: return f"{c} between {q} and {quoted(near(v))}"
    if k==8: return f'not ({ask(c,v,d+1)})'
    return f"({ask(c,v,d+1)} {R.choice(['and','or'])} {ask(c,v,d+1)})"
def run(q,*more):
    r=subprocess.run([BIN,'--folder',T+'/lake',*more,q],capture_output=True,text=True)
    return ([l for l in r.stdout.split('\n') if l and not l.startswith('time_us')][1:] if r.returncode==0 else [r.stderr[:300]]),r.stderr+r.stdout
def make(name,parts):
    t=cat.create_table('d.'+name,S,location=f'file://{T}/lake/{name}')
    for p in parts: t.append(pa.table(p,schema=A))
    m=f'{T}/lake/{name}/metadata/'; shutil.copy(t.metadata_location.replace('file://',''),m+'v1.metadata.json'); open(m+'version-hint.text','w').write('1')
    return [f.file.file_path.replace('file://','') for f in t.scan().plan_files()]
cat=InMemoryCatalog('t',warehouse=f'file://{T}/lake'); cat.create_namespace('d'); C=duckdb.connect(); bad=done=k=0
while done<N:
    k+=1; parts=[]
    for i in range(R.choice([1,1,2,3])):
        n=R.randrange(1,40); parts.append({'id':range(i*100,i*100+n),'s':column(n),'t':column(n)})
    files=make(f't{k}',parts); f=f'read_parquet({files!r})'; C.execute(f'create or replace view t{k} as from {f}')
    vs={c:[x for p in parts for x in p[c]] for c in 'st'}
    for _ in range(min(25,N-done)):
        done+=1; c=R.choice('st'); w=ask(c,vs[c])
        if R.random()<.4: w+=f" and {ask(d:=R.choice('st'),vs[d])}"
        q=f"select {R.choice(['count(*)','count(*),sum(id)','count(*),count(s),count(t),max(id)'])} from {{}} where {w}"
        want=[','.join('NULL' if x is None else str(x) for x in C.execute(q.replace('{}',f't{k}')).fetchone())]
        for name,q2,more in ('iceberg',q.replace('{}',f't{k}'),[]),('without',q.replace('{}',f't{k}'),['--without','counts']),('plain',q.replace('{}',f),[]):
            got,_=run(q2,*more)
            if got!=want: bad+=1; print('DIFFERS',name,q,'\n  ',got,want,vs[c][:5])
make('sure',[{'id':range(200),'s':[f'https://example.org/{i}' for i in range(200)],'t':['x']*200} for _ in range(3)])
for w in "s like 'https://%'","starts_with(s,'https://ex')","s >= 'https' and s < 'i'","t = 'x'","t <> ''","s not in ('a','z')","t in ('x','y')":
    got,said=run(f'select count(*) from sure where {w}','--stats'); n=int(re.search(r'bytes_read: (\d+)',said)[1]) if 'bytes_read' in said else 0
    if got!=['600'] or n: bad+=1; print('READS',w,got,n)
shutil.rmtree(T); print(f'{N} queries, {bad} wrong'); sys.exit(bad>0)
