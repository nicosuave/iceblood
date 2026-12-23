# nested types whose schema changed between files, compared with what pyiceberg reads
from place import TESTS
import csv,io,os,shutil,random,subprocess,sys,duckdb,pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *
BIN=sys.argv[1]; SEED=int(sys.argv[2]); rnd=random.Random(SEED); W=f'{TESTS}/evo{SEED}'; shutil.rmtree(W,ignore_errors=True); os.makedirs(W)
c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d'); con=duckdb.connect(); bad=n=0
def value(t,o=True):
    if o and rnd.random()<.2: return None
    if pa.types.is_struct(t): return {f.name:value(f.type,f.nullable) for f in t}
    if pa.types.is_map(t): return [(k,value(t.item_type)) for k in rnd.sample(['a','b','c'],rnd.randrange(4))]
    if pa.types.is_list(t) or pa.types.is_large_list(t): return [value(t.value_type,t.value_field.nullable) for _ in range(rnd.randrange(4))]
    if pa.types.is_floating(t): return rnd.randrange(99)/4
    if pa.types.is_integer(t): return rnd.randrange(-9,2**31)
    return rnd.choice(['','x','yy',"q'"])
for v in range(6):
    S=lambda b:StructType(NestedField(b+1,'a',IntegerType(),required=False),NestedField(b+2,'b',StringType(),required=False),NestedField(b+3,'f',FloatType(),required=False))
    sch=Schema(NestedField(1,'id',LongType(),required=True),NestedField(2,'s',S(100),required=False),NestedField(3,'l',ListType(300,S(200),element_required=False),required=False),NestedField(4,'m',MapType(400,StringType(),401,S(500),value_required=False),required=False),NestedField(5,'li',ListType(600,IntegerType(),element_required=False),required=False))
    t=c.create_table(f'd.t{v}',schema=sch); at=0; extra=0
    for step in range(4):
        if step:
            with t.update_schema() as u:
                for p in ('s',('l','element'),('m','value')):
                    P=(p,) if isinstance(p,str) else p; st=t.schema().find_field('.'.join(P)).field_type; names=[f.name for f in st.fields]; k=rnd.randrange(5); pick=rnd.choice(names)
                    if k==0: extra+=1; u.add_column((*P,f'n{extra}'),rnd.choice([StringType(),LongType(),ListType(1,IntegerType(),element_required=False)]))
                    elif k==1: extra+=1; u.rename_column((*P,pick),f'r{extra}')
                    elif k==2 and len(names)>1: u.delete_column((*P,pick))
                    elif k==3:
                        for f in st.fields:
                            if isinstance(f.field_type,IntegerType): u.update_column((*P,f.name),LongType())
                            if isinstance(f.field_type,FloatType): u.update_column((*P,f.name),DoubleType())
                    elif len(names)>1: u.move_first((*P,names[-1]))
                if step==2: u.update_column(('li','element'),LongType())
            t=c.load_table(f'd.t{v}')
        a=t.schema().as_arrow(); r=rnd.choice([10,3000]); t.append(pa.Table.from_pylist([dict(id=at+i,**{f.name:value(f.type) for f in list(a)[1:]}) for i in range(r)],schema=a)); at+=r
    m=c.load_table(f'd.t{v}').metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-len('.metadata.json')])
    w=c.load_table(f'd.t{v}').scan().to_arrow(); con.register(f't{v}',w)
    xs=['s::varchar','l::varchar','m::varchar','li::varchar','l[1]::varchar',"m['a']::varchar",'li[1]+1','len(l)']+[f's.{f.name}::varchar' for f in w.schema.field('s').type]+[f'l[1].{f.name}::varchar' for f in w.schema.field('l').type.value_type]
    # Filters on what is in lists and maps, which files may lack, or have of another type.
    leaves=[f'l[{i}].{f.name}' for f in w.schema.field('l').type.value_type for i in(1,2) if not pa.types.is_nested(f.type)]+[f"m['a'].{f.name}" for f in w.schema.field('m').type.item_type if not pa.types.is_nested(f.type)]+['li[1]','li[-1]']
    lit=lambda e:(lambda y:'null' if y is None else "'"+y.replace("'","''")+"'" if isinstance(y,str) else repr(y))(con.execute(f'select {e} from t{v} order by {e} is null, hash(id+{rnd.randrange(99)}) limit 1').fetchone()[0])
    pairs=[(x,wh) for x in xs for wh in('1=1','id%5=1')]+[('len(l)',f'{e} {rnd.choice(["=","=","<",">=","<>"])} {lit(e)}') for e in leaves for _ in range(3)]+[('len(l)',f'list_contains(li,{lit("li[1]")})')]
    for x,wh in pairs:
            q=f'select id,{x} as x from t{v} where {wh} order by id'; n+=1
            r=subprocess.run([BIN,'--folder',W+'/d',q],env={'PATH':'/usr/bin'},capture_output=True,text=True); want=[['NULL' if z is None else str(z) for z in y] for y in con.execute(q).fetchall()]
            got=list(csv.reader(io.StringIO(r.stdout,newline='')))[1:]
            if got!=want:
                bad+=1
                if bad<6: d=next((i for i in range(min(len(got),len(want))) if got[i]!=want[i]),-1); print('BAD',q,r.stderr[:300],'\n want',want[d],'\n got',got[d] if got else '')
print(SEED,n,'queries',bad,'wrong')
sys.exit(bool(bad))
