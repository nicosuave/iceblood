"""Random `min`, `max`, `arg_max` and the like, and first rows of an order, over a table large enough that only what can hold them is opened, sorted columns and shuffled ones.

usage: extremes.py ICEBLOOD SEED N
Compares an Iceberg table, also after rows were deleted from it, and the plain Parquet files with DuckDB. Ends by checking that
the greatest value of a sorted column reads little. Needs duckdb, pyarrow and pyiceberg."""
import glob,os,random,re,shutil,subprocess,sys,tempfile
from datetime import date,datetime,timedelta
from decimal import Decimal
import duckdb,pyarrow as pa
from pyiceberg.catalog.memory import InMemoryCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *
BIN,seed,N=os.path.abspath(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); T=tempfile.mkdtemp(prefix='iceblood-extremes-')
F,ROWS=6,30_000
cat=InMemoryCatalog('t',warehouse=f'file://{T}/lake'); cat.create_namespace('d')
S=Schema(NestedField(1,'id',LongType()),NestedField(2,'n',LongType()),NestedField(3,'d',DateType()),NestedField(4,'ts',TimestampType()),NestedField(5,'m',DecimalType(12,2)),NestedField(6,'w',DecimalType(30,3)),
         NestedField(7,'s',StringType()),NestedField(8,'f',DoubleType()),NestedField(9,'void',LongType()),NestedField(10,'k',IntegerType()))
t=cat.create_table('d.t',S,location=f'file://{T}/lake/t'); A=S.as_arrow()
def some(v,share): return [None if R.random()<share else x for x in v]
def batch(k,n=ROWS):
    r=range(n); gone=R.choice([0,.1,1]) if k%3==0 else .05
    c={'id':[k*n+i for i in r],'n':some([R.randrange(-10**6,10**6) for _ in r],gone),'d':some([date(2020,1,1)+timedelta(k*30+R.randrange(40)) for _ in r],.1),'ts':[datetime(2020,1,1)+timedelta(seconds=R.randrange(10**8)) for _ in r],
       'm':some([Decimal(R.randrange(-10**6,10**6))/100 for _ in r],.1),'w':[Decimal(R.randrange(-10**20,10**20))/1000 for _ in r],'s':some([R.choice(['','a','same start ','é'])+str(R.randrange(10**R.randrange(1,6))) for _ in r],.1),
       'f':some([R.choice([-1.0,1.0])*R.random() for _ in r],.1),'void':[None]*n,'k':[R.randrange(1000) for _ in r]}
    return pa.table({f.name:pa.array(c[f.name],f.type) for f in A},schema=A)
for k in R.sample(range(F),F): t.append(batch(k))
files=[f.file.file_path.replace('file://','') for f in t.scan().plan_files()]
m=f'{T}/lake/t/metadata/'; shutil.copy(t.metadata_location.replace('file://',''),m+'v1.metadata.json'); open(m+'version-hint.text','w').write('1')
C=duckdb.connect(); plain=f'read_parquet({files!r})'; C.execute(f'create view t as from {plain}')
def ice(q,*more):
    r=subprocess.run([BIN,'--folder',T+'/lake',*more,q],capture_output=True,text=True)
    return ([l for l in r.stdout.split('\n') if l and not l.startswith('time_us')][1:] if r.returncode==0 else [r.stderr[:300]]),r.stderr+r.stdout
cols=['id','n','d','ts','m','w','s','f','void','k']
def cond(): return R.choice([f'k<{R.choice([1,5,300])}',f'k={R.randrange(1200)}',f'id%{R.choice([2,1000,70001])}=1','n>999000','n is null',"s like 'same%'",'id<0',f'id between {(a:=R.randrange(F*ROWS))} and {a+R.randrange(50000)}',"d>=date '2020-04-01' and k<50",'n+k<0','f>0.999'])
def call(): return f"{R.choice(['min','max'])}({R.choice(cols)})"+(f' filter (where {cond()})' if R.random()<.2 else '')
def ask():
    w=f' where {cond()}' if R.random()<.7 else ''; one=call()
    k=R.randrange(9)
    if k>=5:
        c,o=R.choice(cols),R.choice(cols); down=R.choice(['',' desc']); n=R.randint(1,4)
        if k==5: return f"select {R.choice(['arg_min','arg_max'])}({c},id),{R.choice(['arg_min','arg_max'])}({o},id) from {{}}{w}"
        if k==6: return f"select {R.choice(['first','last'])}({c} order by {o}{down},id)" + (f' filter (where {cond()})' if R.random()<.3 else '') + f" from {{}}{w}"
        if k==7: return f"select list_sum({R.choice(['min','max'])}(id,{n})),list_sum({R.choice(['arg_min','arg_max'])}(k,id,{n})) from {{}}{w}"
        return f"select max(id),min({c}),count({o}) from (select * from {{}}{w} order by {o}{down} nulls {R.choice(['first','last'])},id limit {n}) q"
    if k==0: return f'select {one},{call()} from {{}}{w}'
    if k==1: c=R.choice(cols); return f'select min({c}),max({c}),max({c}) from {{}}{w}'
    if k==2: c=R.choice(cols); return f"select {R.choice(['min','max'])}(x)" + f" from (select {c} x,k from {{}}{w}) q where k<900"
    if k==3: c=R.choice(cols); return f'select count(*) from {{}} where {c}=(select {one.split("(")[0]}({c}) from {{}}{w})'
    return f'select {one} from {{}}{w}'
def show(x): return 'NULL' if x is None else str(x)
bad=0
def compare(n,gone,ways):
    global bad
    for i in range(n):
        q=ask(); want=','.join(map(show,C.execute(q.replace('{}',f'(from t where not ({gone}))')).fetchone()))
        for name,src,more in ways:
            got,_=ice(q.replace('{}',src),*more)
            if got!=[want] and not (len(got)==1 and all(a==b or re.sub(r'\.?0+$','',a)==re.sub(r'\.?0+$','',b) for a,b in zip(got[0].split(','),want.split(',')))): bad+=1; print('DIFFERS',name,q,'\n  ',got,want)
compare(N,'false',[('iceberg','t',[]),('without','t',['--without','bar']),('plain',plain,[])])
for q in 'select max(id) from t','select max(id) from t where k<500':
    # Manifest bounds would answer the first one without a scan.
    got,said=ice(q,'--stats','--without','counts'); n=int(re.search(r'bytes_read: (\d+)',said)[1]); whole=int(re.search(r'bytes_read: (\d+)',ice(q,'--stats','--without','counts,bar')[1])[1])
    if n*3>whole: bad+=1; print('READS',q,n,'of',whole)
gone=f'id%7=3 or id>{F*ROWS-20000}'; _,said=ice(f'delete from t where {gone}')
if ice('select count(*) from t')[0]!=[str(C.execute(f'select count(*) from t where not ({gone})').fetchone()[0])]: bad+=1; print('DELETE',said[:300])
compare(N//2,gone,[('deleted','t',[])])
shutil.rmtree(T); print(f'{N+N//2} queries, {bad} wrong'); sys.exit(bad>0)
