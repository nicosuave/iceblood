# filters on doubles and floats with NaN, infinities, both zeros and nulls, compared with DuckDB
from place import TESTS
import pyarrow.parquet as pq
import csv,io,os,shutil,random,subprocess,sys,re,duckdb,pyarrow as pa,math
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *
from pyiceberg.partitioning import PartitionSpec,PartitionField
from pyiceberg.transforms import IdentityTransform
BIN,SEED,NQ=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); rnd=random.Random(SEED); W=f'{TESTS}/reals{SEED}'; shutil.rmtree(W,ignore_errors=True); os.makedirs(W)
c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d'); con=duckdb.connect(); con.execute("set threads=2"); bad=n=0; tot=dict(files=0,groups=0,pages=0)
nan=float('nan'); inf=float('inf')
def chunk(k,base,odd):
    out=[]
    for i in range(k):
        r=rnd.random()
        if r<odd: out.append(rnd.choice([nan,nan,-0.0,0.0,inf,-inf,None]))
        else: out.append(base+rnd.randrange(400)/4 if rnd.random()<.98 else base)
    if rnd.random()<.1: out=[rnd.choice([nan,None]) for _ in out]
    if rnd.random()<.1: out=[nan]*k
    return out
NT=5
for v in range(NT):
    sch=Schema(NestedField(1,'id',LongType(),required=False),NestedField(2,'d',DoubleType(),required=False),NestedField(3,'f',FloatType(),required=False),NestedField(4,'p',DoubleType(),required=False),NestedField(5,'k',IntegerType(),required=False))
    spec=PartitionSpec(PartitionField(4,1000,IdentityTransform(),'p')) if v%2 else PartitionSpec()
    t=c.create_table(f'd.t{v}',schema=sch,partition_spec=spec,properties={'write.parquet.row-group-limit':'2000','write.parquet.page-row-limit':'200'}); at=0; all_=[]
    for step in range(5):
        k=rnd.choice([50,3000,6000]); d=[]; f=[]
        while len(d)<k: d+=chunk(500,rnd.randrange(-20,20)*100,rnd.choice([0,0,0,.02,.3])); f+=chunk(500,rnd.randrange(-20,20)*100,rnd.choice([0,0,0,.02,.3]))
        d,f=d[:k],f[:k]; ps=[rnd.choice([1.5,-2.0,0.0,None,inf]+[nan]*(v%2==0)) for _ in range(rnd.choice([1,3]))]
        a=pa.table(dict(id=pa.array(range(at,at+k),pa.int64()),d=pa.array(d,pa.float64()),f=pa.array(f,pa.float32()),p=pa.array([rnd.choice(ps) for _ in range(k)],pa.float64()),k=pa.array([rnd.randrange(50) for _ in range(k)],pa.int32()))); at+=k
        if v%2==0 and rnd.random()<.6:
            p=f'{W}/x{v}_{step}.parquet'; con.register('a',a)
            if rnd.random()<.7: pq.write_table(a,p,write_page_index=True,data_page_size=1024,write_batch_size=100,use_dictionary=False,row_group_size=2500)
            else: con.execute(f"copy (select * from a order by id) to '{p}' (format parquet,row_group_size 2048)")
            con.unregister('a'); t.add_files([p])
        else: t.append(a)
        all_.append(a)
    m=c.load_table(f'd.t{v}').metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-len('.metadata.json')])
    con.register('w',pa.concat_tables(all_)); con.execute(f'create table t{v} as select * from w')
def const():
    r=rnd.random()
    if r<.15: return "'nan'::double"
    if r<.25: return rnd.choice(["'inf'::double","'-inf'::double"])
    if r<.35: return rnd.choice(['0.0::double','-0.0::double'])
    return f'({rnd.randrange(-8400,8400)/4})::double'
def pred(dep=0):
    r=rnd.random()
    if dep<2 and r<.3: return f"({pred(dep+1)} {rnd.choice(['and','or','or'])} {pred(dep+1)})"
    if r<.36: return f'not ({pred(dep+1)})' if dep<3 else 'k<9'
    if r<.42: return rnd.choice(['k<9','id>4000','k=3'])
    x=rnd.choice(['d','d','f','p']); q=rnd.random()
    if q<.55: 
        a,b=x,const()
        if x=='p' and rnd.random()<.6: b=rnd.choice(['1.5::double','(-2.0)::double',"'nan'::double",'0.0::double'])
        if rnd.random()<.2:a,b=b,a
        return f"{a} {rnd.choice(['<','<=','>','>=','=','<>'])} {b}"
    if q<.7: return f"{x} between {const()} and {const()}"
    if q<.85: return f"{x} {rnd.choice(['in','in','not in'])} ({','.join(const() for _ in range(rnd.randrange(1,5)))})"
    if q<.93: return f"{x} is {rnd.choice(['','not '])}null"
    return f'isnan({x})'
P=0
for i in range(NQ):
    q=f"select count(*) as n,sum(id) as s,min(d) as a,max(f) as b from t{rnd.randrange(NT)} where {pred()}"
    if i%5==0: q=f"select count(*) as n from t{rnd.randrange(NT)} where {pred()}"
    n+=1; want=[['NULL' if z is None else str(z) for z in y] for y in con.execute(q).fetchall()]
    r=subprocess.run([BIN,'--warehouse',W+'/d','--stats',q],env={'PATH':'/usr/bin'},capture_output=True,text=True)
    got=list(csv.reader(io.StringIO(r.stdout)))[1:]
    P+=sum(map(int,re.findall(r"pages_pruned: (\d+)",r.stderr)))
    for k in tot:
        for z in re.findall(rf'(\d+)[^\n,;]*{k}[^\n,;]*(?:skipped|pruned)',r.stderr)+re.findall(rf'{k}_pruned\D*(\d+)',r.stderr): tot[k]+=int(z)
    if [[g.replace('-0.0','0.0') for g in y] for y in got]!=[[g.replace('-0.0','0.0') for g in y] for y in want]:
        bad+=1
        if bad<6: print('BAD',q,r.stderr[:300],'\n want',want,'\n got',got)
print(SEED,n,'queries',bad,'wrong',tot,"pages",P)
sys.exit(bool(bad))
