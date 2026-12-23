# Variants as Arrow over HTTP, and from ORC and Avro files, compared with DuckDB: more.py BIN
import sys,os,tempfile,subprocess,time,urllib.request,duckdb,pyarrow as pa,pyarrow.parquet as pq,pyarrow.orc as po,json,csv,io
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import tab
B=sys.argv[1]; W=tempfile.mkdtemp(prefix='more'); W2=W+'/cols'; subprocess.run([sys.executable,'-I',os.path.dirname(os.path.abspath(__file__))+'/cols.py',B,'1'],env={**os.environ,'KEEP':W2},check=True); c=duckdb.connect(); c.sql("set timezone='UTC'")
c.execute("""create table t as select i::bigint id, case when i%11=0 then null when i%5=0 then i::variant when i%5=1 then ('{"a":'||i||',"b":["x",'||i||',null],"c":{"d":"é"}}')::json::variant when i%5=2 then (i||'z')::variant when i%5=3 then (i*0.25)::double::variant else [i::bigint,null]::variant end v from range(20000) r(i)""")
V={'type':'variant'}
F=[{'id':1,'name':'id','type':'long','required':False},{'id':2,'name':'v','type':'variant','required':False}]
c.execute(f"copy t to '{W}/p.parquet' (format parquet, shredding {{'v':'VARIANT'}})")
x=pq.read_table(W+'/p.parquet').combine_chunks(); v=x['v'].combine_chunks(); v=getattr(v,'storage',v); print(v.type)
v=pa.StructArray.from_arrays([pc for pc in (v.field('metadata'),v.field('value'))],names=['metadata','value'],mask=v.is_null())
po.write_table(pa.table({'id':x['id'],'v':v}),W+'/p.orc',compression='zstd',stripe_size=70000)
def zz(n): n=(n<<1)^(n>>63); o=b''; 
def zz(n):
    n=(n<<1)^(n>>63); o=b''
    while n>127: o+=bytes([n&127|128]); n>>=7
    return o+bytes([n])
S={'type':'record','name':'r','fields':[{'name':'id','type':'long','field-id':1},{'name':'v','field-id':2,'type':['null',{'type':'record','name':'r2','logicalType':'variant','fields':[{'name':'metadata','type':'bytes'},{'name':'value','type':'bytes'}]}]}]}
o=b'Obj\x01'+zz(2)+b''.join(zz(len(k))+k+zz(len(w))+w for k,w in [(b'avro.schema',json.dumps(S).encode()),(b'avro.codec',b'null')])+zz(0)+b'S'*16
rows=[zz(i)+(zz(0) if r is None else zz(1)+zz(len(r['metadata']))+r['metadata']+zz(len(r['value']))+r['value']) for i,r in zip(x['id'].to_pylist(),v.to_pylist())]
for k in range(0,len(rows),3000):
    b=b''.join(rows[k:k+3000]); o+=zz(len(rows[k:k+3000]))+zz(len(b))+b+b'S'*16
open(W+'/p.avro','wb').write(o)
for f in ('parquet','orc','avro'): tab.table(f'{W}/{f}_t',F,[f'{W}/p.{f}'],rows=20000)
def run(q):
    p=subprocess.run([B,'--warehouse',W,'--file','/dev/stdin'],input=q+';',capture_output=True,text=True); return p.stderr[:300] if p.returncode else [tuple(r) for r in csv.reader(io.StringIO(p.stdout))][1:]
for q in ('select id,v from T order by id','select id,v.a,v.c.d from T where id%77=1 order by id','select id,v from T where id between 7000 and 7010 order by id'):
    w=[tuple('NULL' if y is None else y for y in r) for r in c.sql(f"select columns(*)::varchar from ({q.replace('T','t')})").fetchall()]
    for f in ('parquet','orc','avro'):
        g=run(q.replace('T',f+'_t')); g=g if isinstance(g,str) else [tuple(y or 'NULL' for y in r) for r in g]; print(f,q,'same' if g==w else ('DIFF',str(g)[:300],str(w)[:200]))
port=8197; s=subprocess.Popen([B,'serve','--listen',f'127.0.0.1:{port}','--warehouse',W2],stderr=subprocess.DEVNULL,stdout=subprocess.DEVNULL); time.sleep(.7)
def plain(a):
    a=getattr(a,'storage',a)
    if pa.types.is_struct(a.type): return pa.StructArray.from_arrays([plain(a.field(i)) for i in range(a.type.num_fields)],fields=[pa.field(a.type.field(i).name,plain(a.field(i)).type) for i in range(a.type.num_fields)],mask=a.is_null())
    if pa.types.is_list(a.type): return pa.ListArray.from_arrays(a.offsets,plain(a.values),mask=a.is_null()) if a.offset==0 else a
    return a
try:
    for q in ('select id,v,s,l from t order by id','select v from t where id<0','select v.a from t where id<50'):
        r=urllib.request.Request(f'http://127.0.0.1:{port}/v1/query',data=q.encode(),headers={'Accept':'application/vnd.apache.arrow.stream'}); g=pa.ipc.open_stream(urllib.request.urlopen(r).read()).read_all(); g.validate(full=True)
        print(q,g.num_rows,str(g.schema)[:700])
    r=urllib.request.Request(f'http://127.0.0.1:{port}/v1/query',data=b'select id,v from t order by id',headers={'Accept':'application/vnd.apache.arrow.stream'}); g=pa.ipc.open_stream(urllib.request.urlopen(r).read()).read_all().combine_chunks()
    # Back through a Parquet file and our own reader, which the vectors have checked: the bytes have to be a variant.
    pq.write_table(pa.table({'id':g['id'],'v':plain(g['v'].combine_chunks())}),W+'/a.parquet'); tab.table(W+'/arrow_t',F,[W+'/a.parquet'],rows=g.num_rows)
    a=run('select id,v from arrow_t order by id'); p=subprocess.run([B,'--warehouse',W2,'--file','/dev/stdin'],input='select id,v from t order by id;',capture_output=True,text=True).stdout; b=[tuple(r) for r in csv.reader(io.StringIO(p))][1:]
    print('arrow round trip','same' if a==b else ('DIFF',str(a)[:300],str(b)[:300]),len(b))
    try: print('duckdb on arrow',c.sql('select v from g limit 3').fetchall())
    except Exception as e: print('duckdb on arrow:',str(e)[:200])
finally: s.kill(); s.wait()
