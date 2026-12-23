# Makes the file that pkg/lake/variant_tests.blood holds: embed.py prints it as the constant `SHREDDED`.
import duckdb,pyarrow as pa,pyarrow.parquet as pq,tempfile
d=tempfile.mkdtemp(); c=duckdb.connect()
c.execute("""create table t as select id,s::json::variant v from (values (0::bigint,'{"a":1,"l":[1,"x",null],"n":{"k":"p"}}'),(1,'{"a":"one","l":[],"n":{"k":"q","z":true},"b":[2.5]}'),(2,null),(3,'[1,2]'),(4,'{"n":7}'),(5,'{"a":5,"l":[3]}')) t(id,s)""")
c.execute(f"copy t to '{d}/v.parquet' (format parquet, shredding {{'v':'STRUCT(a BIGINT, l BIGINT[], n STRUCT(k VARCHAR))'}})")
x=pq.read_table(d+'/v.parquet').combine_chunks(); v=x['v'].combine_chunks(); v=getattr(v,'storage',v); i=x['id'].combine_chunks()
def f(n,t,k): return pa.field(n,t,metadata={'PARQUET:field_id':str(k)})
st=pa.struct([f('v',v.type,4),f('i',pa.int64(),5)]); lt=pa.list_(f('element',v.type,7))
s=pa.StructArray.from_arrays([v,i],names=['v','i']).cast(st)
l=pa.ListArray.from_arrays(pa.array([0,2,2,2,3,4,4],pa.int32()),v.take(pa.array([1,2,0,3])),mask=pa.array([False,False,True,False,False,False])).cast(lt)
pq.write_table(pa.Table.from_arrays([i,v,s,l],schema=pa.schema([f('id',pa.int64(),1),f('v',v.type,2),f('s',st,3),f('l',lt,6)])),d+'/o.parquet',compression='zstd',store_schema=False,write_statistics=['v.typed_value.n.typed_value.k.value','v.typed_value.n.typed_value.k.typed_value','v.typed_value.a.value','v.typed_value.a.typed_value'])
h=open(d+'/o.parquet','rb').read().hex(); L=[h[k:k+176] for k in range(0,len(h),176)]
print(f"priv const SHREDDED: [str; {len(L)}] = [\n"+''.join(f'    "{x}",\n' for x in L)+"]")
