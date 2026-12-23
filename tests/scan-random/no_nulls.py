"""Random filters that ask about nulls, over columns that metadata shows to have none, some, or none in some files only.

usage: no_nulls.py ICEBLOOD SEED N
Compares plain Parquet files and an Iceberg table with DuckDB over the same files, with and without what metadata says. Ends by
checking that a question which metadata answers reads no column. Needs duckdb, pyarrow and pyiceberg."""
import glob,json,os,random,re,shutil,subprocess,sys,tempfile
import duckdb,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.memory import InMemoryCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *
BIN,seed,N=os.path.abspath(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); T=tempfile.mkdtemp(prefix='iceblood-nulls-'); os.makedirs(T+'/plain')
def some(v,share): return [None if R.random()<share else x for x in v]
cat=InMemoryCatalog('t',warehouse=f'file://{T}/lake'); cat.create_namespace('d')
S=Schema(NestedField(1,'id',LongType(),required=True),NestedField(2,'whole',LongType()),NestedField(3,'part',LongType()),NestedField(4,'gaps',LongType()),NestedField(5,'s',StringType()),NestedField(6,'f',DoubleType()))
t=cat.create_table('d.t',S,location=f'file://{T}/lake/t'); A=S.as_arrow()
def batch(k,n=2000,more=False):
    c={'id':range(k*n,k*n+n),'whole':[R.randrange(50) for _ in range(n)],'part':some([R.randrange(50) for _ in range(n)],0 if k%2 else .3),'gaps':some([R.randrange(50) for _ in range(n)],.2),
       's':[R.choice(['','a','bb','long '*9]) for _ in range(n)],'f':[R.choice([0.0,-1.5,2.25,float('nan')]) for _ in range(n)]}
    a=pa.table({f.name:pa.array(c[f.name],f.type) for f in A},schema=A)
    return a.append_column(pa.field('late',pa.int64()),pa.array([R.randrange(50) for _ in range(n)],pa.int64())) if more else a
for k in range(4): t.append(batch(k))
with t.update_schema() as u: u.add_column('late',LongType())
for k in range(4,6): t.append(batch(k,more=True))
files=[f.file.file_path.replace('file://','') for f in t.scan().plan_files()]
m=f'{T}/lake/t/metadata/'; shutil.copy(t.metadata_location.replace('file://',''),m+'v1.metadata.json'); open(m+'version-hint.text','w').write('1')
C=duckdb.connect(); C.execute(f"create view t as from read_parquet({files!r},union_by_name=true)")
nums=['id','whole','part','gaps','late']; every=nums+['s','f']
def ask(d=0):
    k=R.randrange(9 if d<2 else 6); c=R.choice(every); n=R.choice(nums); v=R.randrange(50)
    if k==0: return f'{c} is null'
    if k==1: return f'{c} is not null'
    if k==2: return f"coalesce({n},{R.choice(nums+[str(v)])},{v}) {R.choice(['<','=','>='])} {v}"
    if k==3: return f"{n} is {R.choice(['','not '])}distinct from {R.choice([str(v),R.choice(nums),'null'])}"
    if k==4: return f"{n} {R.choice(['<','=','>','<>'])} {v}"
    if k==5: return R.choice(["s = 'a'","f > 0","coalesce(s,'x') <> 'a'",f'({n} is null) = ({R.choice(every)} is null)'])
    if k==6: return f'not ({ask(d+1)})'
    return f"({ask(d+1)} {R.choice(['and','or'])} {ask(d+1)})"
def ice(q,*more):
    r=subprocess.run([BIN,'--folder',T+'/lake',*more,q],capture_output=True,text=True)
    return ([l for l in r.stdout.split('\n') if l and not l.startswith('time_us')][1:] if r.returncode==0 else [r.stderr[:300]]),r.stderr+r.stdout
bad=0
for i in range(N):
    w=f'where {ask()}'; out='count(*),count(part),sum(id),count(late),count(s)' if R.random()<.7 else 'count(*)'
    if R.random()<.2: q=f'select {out} from t left join (select id j,whole g from {{}} {w}) on j=id where g is null'
    else: q=f'select {out} from {{}} {w}'
    want=[','.join('NULL' if x is None else str(x) for x in C.execute(q.format('t')).fetchone())]
    plain=q.replace(' from t left',f' from read_parquet({files!r},union_by_name=true) t left').format(f'read_parquet({files!r},union_by_name=true)')
    for name,q2,more in ('iceberg',q.format('t'),[]),('without',q.format('t'),['--without','counts']),('plain',plain,[]):
        got,_=ice(q2,*more)
        if got!=want: bad+=1; print('DIFFERS',name,q,'\n  ',got,want)
for w in 'whole is not null','id is not null','whole is not null and id is not null','not (whole is null)':
    got,said=ice(f'select count(*) from t where {w}','--stats'); n=int(re.search(r'bytes_read: (\d+)',said)[1]) if 'bytes_read' in said else 0
    if got!=['12000'] or n: bad+=1; print('READS',w,got,n)
shutil.rmtree(T); print(f'{N} queries, {bad} wrong'); sys.exit(bad>0)
