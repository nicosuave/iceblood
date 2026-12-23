# Variant columns of tables, shredded at random by DuckDB, compared with DuckDB over the same files: cols.py BIN [SEED] [ROWS]
# With WRITE=1 in the environment the table is one that iceblood wrote from those.
import pyarrow as pa,pyarrow.parquet as pq
import sys,os,shutil,tempfile,json,random,subprocess,csv,io,duckdb,concurrent.futures as cf
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from tab import table,written
B=sys.argv[1]; seed=int(sys.argv[2]) if len(sys.argv)>2 else 1; N=int(sys.argv[3]) if len(sys.argv)>3 else 3000; R=random.Random(seed)
W=os.environ.get('KEEP') or tempfile.mkdtemp(prefix='cols'); os.makedirs(W,exist_ok=True); c=duckdb.connect(); c.sql("set timezone='UTC'")
S=['a','b','x','','NULL','a b','c,d','it\'s','"q"','[1]','7','1.5','2020-01-01','é','日本','(x)']; K=['a','b','k','x y','l']
def q(s): return s.replace("'","''")
def rv(d=0):
    r=R.random()
    if d<3 and r<.15: return [rv(d+1) for _ in range(R.randint(0,3))]
    if d<3 and r<.3: return {k:rv(d+1) for k in R.sample(K,R.randint(0,4))}
    return R.choice([None,True,R.randint(-9,9),R.randint(-10**12,10**12),2.5,-0.5,round(R.uniform(-1e3,1e3),3),R.choice(S),R.choice(S)])
def typ(d=0):
    r=R.random()
    if d<2 and r<.45: return {k:typ(d+1) for k in R.sample(K,R.randint(1,4))}
    if d<2 and r<.6: return [typ(d+1)]
    return R.choice(['BIGINT','VARCHAR','DOUBLE','BOOLEAN','VARCHAR','BIGINT'])
def like(t,d=0):
    if R.random()<.12: return rv(d)
    if isinstance(t,dict):
        o={k:like(x,d+1) for k,x in t.items() if R.random()<.85}
        if R.random()<.2: o[R.choice(K+['zz'])]=rv(d+1)
        return o
    if isinstance(t,list): return [like(t[0],d+1) for _ in range(R.randint(0,3))]
    return {'BIGINT':lambda:R.choice([R.randint(-9,9),R.randint(-10**12,10**12)]),'VARCHAR':lambda:R.choice(S),'DOUBLE':lambda:R.choice([2.5,-.5,1e300]),'BOOLEAN':lambda:R.random()<.5}[t]()
def sql(t):
    if isinstance(t,dict): return 'STRUCT('+', '.join(f'"{k}" {sql(x)}' for k,x in t.items())+')'
    if isinstance(t,list): return sql(t[0])+'[]'
    return t
T=typ(); files=[]
for f in range(3):
    rows=[(f*N+i,None if R.random()<.05 else json.dumps(like(T),ensure_ascii=False)) for i in range(N)]
    c.execute('create or replace table j(id bigint,s varchar)')
    with open(W+'/j.csv','w',newline='') as h: csv.writer(h,quoting=csv.QUOTE_NOTNULL).writerows(rows)
    c.execute(f"insert into j select * from read_csv('{W}/j.csv',header=false,columns={{id:'bigint',s:'varchar'}},quote='\"',escape='\"')")
    c.execute("create or replace table t as select id,s::json::variant v,{'v':s::json::variant,'i':id} s,case when id%7>0 then list_transform(range(id%3),lambda z: s::json::variant) end l from j order by id")
    t=T if f==0 else typ(); sh=R.choice(['',f", shredding {{'v':'{q(sql(t))}'}}",f", shredding {{'v':'{q(sql(t))}'}}"])
    if f==0: sh=f", shredding {{'v':'{q(sql(t))}'}}"
    p=f'{W}/f{f}.parquet'; c.execute(f"copy (select id,v from t) to '{p}' (format parquet{sh})"); c.execute(('create table all_ as ' if f==0 else 'insert into all_ ')+'select * from t')
    # DuckDB can't write a variant inside something else, so its column goes in there as the group it is.
    x=pq.read_table(p).combine_chunks(); v=x['v'].combine_chunks() if hasattr(x['v'],'combine_chunks') else x['v']; v=getattr(v,'storage',v); i=x['id'].combine_chunks()
    s=pa.StructArray.from_arrays([v,i],names=['v','i']); n=len(i); ids=i.to_pylist()
    off=[0]; take=[]; null=[]
    for k in range(n):
        null.append(ids[k]%7==0)
        if ids[k]%7: take+=[k]*(ids[k]%3)
        off.append(len(take))
    l=pa.ListArray.from_arrays(pa.array(off,pa.int32()),v.take(pa.array(take,pa.int64())),mask=pa.array(null))
    def fld(n,t,i): return pa.field(n,t,metadata={'PARQUET:field_id':str(i)} if WITH else None)
    WITH=R.random()<.5
    st=pa.struct([fld('v',v.type,4),fld('i',pa.int64(),5)]); sch=pa.schema([fld('id',pa.int64(),1),fld('v',v.type,2),fld('s',st,3),fld('l',pa.list_(fld('element',v.type,7)),6)])
    pq.write_table(pa.Table.from_arrays([i,v,s.cast(st),l.cast(sch.field('l').type)],schema=sch),p,row_group_size=R.choice([700,2048,100000]),write_page_index=R.random()<.6,data_page_size=R.choice([2000,20000,1000000]),use_dictionary=R.random()<.7,data_page_version=R.choice(['1.0','2.0']),compression=R.choice(['snappy','zstd','none'])); files.append(p)
F=[{'id':1,'name':'id','type':'long','required':False},{'id':2,'name':'v','type':'variant','required':False},{'id':3,'name':'s','required':False,'type':{'type':'struct','fields':[{'id':4,'name':'v','type':'variant','required':False},{'id':5,'name':'i','type':'long','required':False}]}},{'id':6,'name':'l','required':False,'type':{'type':'list','element-id':7,'element':'variant','element-required':False}}]
table(W+'/t',F,files); c.execute("drop table t; alter table all_ rename to t"); bad=0; W0=W
if os.environ.get('WRITE'): W,bad=written(B,W,'id bigint, v variant, s struct(v variant, i bigint), l variant[]',3*N,N//2+1,c)
print(sql(T)[:200])
Q='''select id,v from t order by id
select id,s from t order by id
select id,l from t order by id
select id,s.v,s.i from t where id%13=0 order by id
select id,v from t where id between 1500 and 1510 order by id
select id,v from t where id>8000 order by id
select count(v),count(*) from t
select count(*) from t where v is null
select id,v.a,v['b'],v.k.a,v.l[1],v['x y'] from t order by id
select v.a,count(*) from t group by v.a having count(*)=1 order by 1
select id,v.a::varchar from t where v.b is not null order by id
select id,variant_typeof(v.a) from t where not variant_type(v,'a') in ('INT64','UINT64','DECIMAL') order by id
select max(v.a),min(v.a) from t where v.a is not null
select max(id) from t where v.a=5
select id,v.b from t where v.b='a b' order by id
select id from t where v.a>5 and v.a<8 order by id
select id from t where v.k.a::varchar like '%b%' order by id
select id,l[1].a,l[2] from t where id<3000 order by id
select a.id,b.id from t a join t b on a.v.b=b.v.b and a.id<100 and b.id<100 order by 1,2
select id,v from t order by v,id limit 50
select id,v.a from t order by v.a desc,id limit 20'''.split('\n')
def run(x):
    p=subprocess.run([B,'--warehouse',W,'--file','/dev/stdin'],input=x+';',capture_output=True,text=True)
    if p.returncode: return 'ERR '+p.stderr[:300]
    r=list(csv.reader(io.StringIO(p.stdout)))[1:]; return [tuple(y) for y in r]
def d(v): return 'NULL' if v is None else v
def n(rs): return [tuple(x.replace("''=","'': ") for x in r) for r in rs]
with cf.ThreadPoolExecutor(3) as ex:
    ours=list(ex.map(run,Q))
for x,o in zip(Q,ours):
    try:
        r=c.sql(x); w=[tuple(d(v) for v in y) for y in c.sql(f"select {','.join('columns(*)::varchar' for _ in [0])} from ({x})").fetchall()]
    except Exception as e: w='ERR '+str(e)[:200]
    if isinstance(o,str) or isinstance(w,str):
        if not (isinstance(o,str) and isinstance(w,str)): bad+=1; print('DIFF',x,'\n   duckdb',str(w)[:200],'\n   ours  ',str(o)[:300])
        continue
    o=[tuple('NULL' if v=='' else v for v in y) for y in o]; w=[tuple('NULL' if v=='' else v for v in y) for y in w]
    if n(o)!=n(w):
        bad+=1; print('DIFF',x,len(w),len(o)); k=0
        for a,b in zip(w,o):
            if n([a])!=n([b]): print('   duckdb',str(a)[:300],'\n   ours  ',str(b)[:300]); k+=1
            if k==2: break
print(len(Q),'queries',bad,'different, seed',seed)
if not os.environ.get('KEEP') and not bad: shutil.rmtree(W0)
sys.exit(bad>0)
