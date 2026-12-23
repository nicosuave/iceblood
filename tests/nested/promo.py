from place import TESTS
import duckdb,os,shutil,subprocess,sys,json,glob,random,csv,io,datetime as dt,pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *
W=f'{TESTS}/promo'; shutil.rmtree(W,ignore_errors=True); os.makedirs(W); c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d'); rnd=random.Random(4); con=duckdb.connect(); bad=0
for ty,sqlt in (('timestamp','timestamp'),('timestamp_ns','timestamp_ns')):
    n='t'+ty; t=c.create_table('d.'+n,schema=Schema(NestedField(1,'id',LongType()),NestedField(2,'d',DateType()),NestedField(3,'l',ListType(4,DateType(),False)),NestedField(5,'u',LongType())))
    al=[]
    for s in range(3):
        k=2000; a=pa.table({'id':pa.array(range(s*k,s*k+k),pa.int64()),'d':pa.array([None if rnd.random()<.1 else dt.date(1960+s*20,1,1)+dt.timedelta(rnd.randrange(3000)) for _ in range(k)]),'l':pa.array([[dt.date(2000,1,1)+dt.timedelta(rnd.randrange(99))] for _ in range(k)]),'u':pa.array([None]*k,pa.int64())}); t.append(a); al.append(a)
    m=c.load_table('d.'+n).metadata_location; j=json.load(open(m[7:] if m.startswith('file://') else m))
    for s in j['schemas']:
        for f in s['fields']:
            if f['name']=='d': f['type']=ty
            if f['name']=='l': f['type']['element']=ty
            if f['name']=='u': f['type']='unknown'
    j['format-version']=3; j['next-row-id']=0
    json.dump(j,open(m[7:] if m.startswith('file://') else m,'w')); open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-14])
    con.register('w',pa.concat_tables(al)); con.execute(f'create table {n} as select id,d::{sqlt} d,l::{sqlt}[] l, null u from w')
    for q in ("count(*),min(d)::varchar,max(d)::varchar from T","id,d::varchar,l::varchar from T order by id limit 50","count(*) from T where d>timestamp '1985-03-01 12:00:00'","count(*) from T where d=timestamp '1965-03-01'","count(*) from T where d<timestamp '1961-01-01' or d is null","id,u from T order by id limit 3","count(u) from T"):
        q='select '+q.replace('T',n) if 0 else 'select '+q.replace(' T',' '+n)
        want=[['NULL' if z is None else str(z) for z in y] for y in con.execute(q).fetchall()]; r=subprocess.run([sys.argv[1],'--warehouse',W+'/d',q],capture_output=True,text=True); got=list(csv.reader(io.StringIO(r.stdout)))[1:]
        if got!=want: bad+=1; print('BAD',q,r.stderr[:200],want[:3],got[:3])
print('bad',bad)
sys.exit(bool(bad))
