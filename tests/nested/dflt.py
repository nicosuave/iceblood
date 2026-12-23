# Default values of columns added later: dflt.py BIN
from place import TESTS
import os,sys,json,shutil,subprocess,csv,io,duckdb,decimal,pyarrow as pa,random
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *
import pyiceberg.schema as _s
_s.Schema.check_format_version_compatibility=lambda *a: None
W=f'{TESTS}/dflt'; shutil.rmtree(W,ignore_errors=True); os.makedirs(W); c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d')
F=[('b',BooleanType(),True,'BOOLEAN','true'),('b2',BooleanType(),False,'BOOLEAN','false'),('i',IntegerType(),-7,'BIGINT','-7'),('f',FloatType(),1.5,'DOUBLE','1.5'),('g',DoubleType(),-2.25e10,'DOUBLE','-2.25e10'),('h',DoubleType(),3,'DOUBLE','3'),
('d',DateType(),'2017-11-16','DATE',"'2017-11-16'"),('d0',DateType(),'1899-12-31','DATE',"'1899-12-31'"),('m',TimeType(),'22:31:08.123456','TIME',"'22:31:08.123456'"),('t',TimestampType(),'1969-02-28T22:31:08.123','TIMESTAMP',"'1969-02-28 22:31:08.123'"),('z',TimestamptzType(),'2017-11-16T22:31:08.123456+00:00','TIMESTAMPTZ',"'2017-11-16 22:31:08.123456+00'"),
('n',TimestampNanoType(),'2017-11-16T22:31:08.123456789','TIMESTAMP_NS',"'2017-11-16 22:31:08.123456789'"),('p',DecimalType(9,2),'-14.20','DECIMAL(9,2)','-14.20'),('q',DecimalType(38,3),'-12345678901234567890123.456','DECIMAL(38,3)','-12345678901234567890123.456'),('r',DecimalType(38,0),'99999999999999999999','DECIMAL(38,0)','99999999999999999999'),('s',StringType(),"it's",'VARCHAR',"'it''s'"),('u',UUIDType(),'f79c3e09-677c-4bbd-a479-3f349cb785e7','UUID',"'f79c3e09-677c-4bbd-a479-3f349cb785e7'"),('x',BinaryType(),'000102ff','BLOB',"'\\x00\\x01\\x02\\xFF'::BLOB")]
tb=c.create_table('d.t',schema=Schema(NestedField(1,'id',LongType()))); tb.append(pa.table({'id':pa.array(range(5000),pa.int64())}))
with tb.update_schema() as u:
    for n,t,*_ in F: u.add_column(n,t)
tb=c.load_table('d.t'); tb.append(pa.table({'id':pa.array(range(5000,5010),pa.int64())}))
p=tb.metadata_location.removeprefix('file://'); p=c.load_table('d.t').metadata_location.removeprefix('file://'); j=json.load(open(p)); d={n:v for n,_,v,*_ in F}
for s in j['schemas']:
    for f in s['fields']:
        if f['name'] in d: f['initial-default']=d[f['name']]
json.dump(j,open(p,'w')); open(os.path.dirname(p)+'/version-hint.text','w').write(os.path.basename(p)[:-14])
con=duckdb.connect(); con.execute("set timezone='UTC'")
con.execute('create table t as select range id,'+','.join(f"case when range<5000 then {l}::{t} end {n}" for n,_,_,t,l in F)+' from range(5010)')
ops=['=','<','<=','>','>=','<>']; Q=['select * from t where id in (3,4999,5001) order by id','select '+','.join(f'count({n}),min({n}),max({n})' for n,*_ in F if n not in('b','b2','u','x'))+' from t']
for n,_,_,t,l in F:
    for o in ops: Q.append(f'select count(*),sum(id) from t where {n} {o} {l}::{t}')
    Q+= [f'select count(*) from t where {n} is null',f'select {n},count(*) from t group by 1 order by 2',f'select id from t order by {n} desc nulls last,id limit 3',f'select count(*) from t a join t b on a.{n}=b.{n} where a.id<3 and b.id<700']
bad=0
for q in Q:
    q=q.replace("::BLOB::BLOB","::BLOB")
    r=subprocess.run([sys.argv[1],'--warehouse',W+'/d',q],env={},capture_output=True,text=True); got=list(csv.reader(io.StringIO(r.stdout)))[1:]
    w=[['NULL' if x is None else x for x in y] for y in con.execute(f'select columns(*)::varchar from ({q})').fetchall()]
    if got!=w: bad+=1; print('BAD',q,r.stderr[:200] if r.returncode else [(a,b) for g,h in zip(got,w) for a,b in zip(g,h) if a!=b][:4]) if bad<12 else 0
print(len(Q),'queries',bad,'wrong')
sys.exit(bool(bad))
