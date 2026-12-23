# Tables with variants and geometries that iceblood writes, as DuckDB and PyIceberg read them: write.py BIN [SEED] [ROWS]
# Every type that a variant can hold, in columns of their own or not; partitions; and the bounds in the manifests, which have
# to be those of the values.
import sys,os,shutil,tempfile,random,struct,json,glob,re,subprocess,duckdb,pyarrow.parquet as pq
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from tab import table,written
from pyiceberg.manifest import read_manifest_list
from pyiceberg.io.pyarrow import PyArrowFileIO
B=sys.argv[1]; seed=int(sys.argv[2]) if len(sys.argv)>2 else 1; N=int(sys.argv[3]) if len(sys.argv)>3 else 6000; R=random.Random(seed)
W=os.environ.get('KEEP') or tempfile.mkdtemp(prefix='write'); os.makedirs(W,exist_ok=True); c=duckdb.connect(); c.sql("set timezone='UTC'"); bad=0
# A type, and an expression that rises with `i`.
T=[('TINYINT','i%100'),('SMALLINT','i%30000'),('INTEGER','i*7-9000'),('BIGINT','i*5000000000'),('DECIMAL(5,2)','i%400/4'),('DECIMAL(16,4)','i*1000.5'),('DECIMAL(38,10)','i*12345678901234567.25-99'),('DECIMAL(4,4)','i%1000/10000'),
  ('FLOAT','i/3'),('DOUBLE','i/7-100'),('BOOLEAN','i%3=0'),('DATE',"date '1960-01-01'+i::int"),('TIME',"time '00:00:01'+to_seconds(i%80000)"),('TIMESTAMP',"timestamp '1969-12-31'+to_seconds(i*61)"),('TIMESTAMPTZ',"timestamptz '1969-12-31 00:00:00+00'+to_seconds(i*61)"),
  ('TIMESTAMP_NS',"make_timestamp_ns(i*1234567891)"),('UUID',"md5(i::varchar)::uuid"),('BLOB',"('b'||i)::blob"),('VARCHAR',"printf('text %07d and more',i)"),('VARCHAR',"case when i%5=0 then '' else 'é'||(i%77) end")]
NAMES=['a','b','a b',"it's",'back\\slash','','é','q"q','x.y','$','Z']
def lit(s): return "'"+s.replace("'","''")+"'"
def val(i,d=0):
    t,e=R.choice(T); x=f'(({e})::{t})::variant'
    r=R.random()
    if r<.3: x=f'case when i%{R.choice([7,50,997])}=0 then {R.choice(["null","5::variant","1.5::double::variant","{}".format(lit("odd"))+"::variant","[1,2]::variant"])} else {x} end'
    return x
def obj(d=0):
    ks=R.sample(NAMES[:5]+NAMES[6:],R.randint(1,6)); out=[]
    for k in ks:
        r=R.random()
        x=obj(d+1) if d<3 and r<.25 else (f"[{val(0)},{val(0)}]::variant" if d<2 and r<.35 else val(0))
        out.append(f'{lit(k)}: {x}')
    return '{'+', '.join(out)+'}::variant'
V=[obj() if R.random()<.8 else val(0) for _ in range(3)]
E=f'case i%{R.choice([3,20,300])} when 0 then {V[1]} when 1 then {V[2]} else {V[0]} end'
c.execute(f"create table t as select i id,case when i%41<>0 then {E} end v from range({N}) r(i)")
c.execute(f"copy t to '{W}/t.parquet' (format parquet)")
table(W+'/t',[{'id':1,'name':'id','type':'long','required':False},{'id':2,'name':'v','type':'variant','required':False}],[W+'/t.parquet'])
O,n=written(B,W,'id bigint not null, v variant',N,N//2+1,c,R.choice(['',' partitioned by (bucket(3, id))'])); bad+=n
def files(d):
    m=json.load(open(max(glob.glob(d+'/metadata/v*.metadata.json'),key=lambda p:int(os.path.basename(p)[1:].split('.')[0]))))
    if m['format-version']!=3: print('DIFF format version',m['format-version'])
    io=PyArrowFileIO(); s=m['snapshots'][-1]
    return [e.data_file for x in read_manifest_list(io.new_input(s['manifest-list'])) for e in x.fetch_manifest_entry(io)]
def end(b): w=(b[0]>>6)+1; n=int.from_bytes(b[1:1+w],'little'); t=1+w*(n+2); return t+int.from_bytes(b[t-w:t],'little')
# The bounds as SQL sees them: each field's least and greatest value of the file.
def names(b): w=(b[0]>>6)+1; n=int.from_bytes(b[1:1+w],'little'); o=[int.from_bytes(b[1+w*(k+1):1+w*(k+2)],'little') for k in range(n+1)]; t=1+w*(n+2); return [b[t+o[k]:t+o[k+1]].decode() for k in range(n)]
def fields(b): # name -> the bytes of the value
    t=end(b); m=names(b); h=b[t]>>2; ids=((h>>2)&3)+1; w=(h&3)+1; k=4 if h&16 else 1; n=int.from_bytes(b[t+1:t+1+k],'little'); p=t+1+k; at=[int.from_bytes(b[p+n*ids+j*w:p+n*ids+j*w+w],'little') for j in range(n+1)]; q=p+n*ids+(n+1)*w
    return {m[int.from_bytes(b[p+j*ids:p+j*ids+ids],'little')]:one(b,q+at[j]) for j in range(n)}
def one(b,p): # the single value at p: values needn't be in the order of their offsets
    k,h=b[p]&3,b[p]>>2
    return b[p:p+1+(h if k==1 else 4+int.from_bytes(b[p+1:p+5],'little') if h in (15,16) else {0:0,1:0,2:0,3:1,4:2,5:4,8:5,9:9,10:17,11:4,14:4,20:16}.get(h,8))]
def number(b):
    k,h=b[0]&3,b[0]>>2
    if k==1: return b[1:].decode()
    if h in (1,2): return h==1
    if h in (3,4,5,6,11,12,13,17,18,19): return int.from_bytes(b[1:],'little',signed=True)
    if h in (8,9,10): return int.from_bytes(b[2:],'little',signed=True)/10**b[1]
    if h==7: return struct.unpack('<d',b[1:])[0]
    if h==14: return struct.unpack('<f',b[1:])[0]
    if h in (15,16): return b[5:].decode() if h==16 else b[5:]
    return b[1:]
seen=0
for f in files(O+'/t'):
    lo,hi=(f.lower_bounds or {}).get(2),(f.upper_bounds or {}).get(2)
    if f.value_counts.get(2)!=f.record_count: print('DIFF counts',f.value_counts); bad+=1
    if lo is None: continue
    a,b=fields(lo),fields(hi)
    if a.keys()!=b.keys(): print('DIFF bounds of different fields',a.keys(),b.keys()); bad+=1
    for k in a:
        seen+=1; ks=[] if k=='$' else [x.replace("\\'","'").replace('\\\\','\\') for x in k[3:-2].split("']['")]
        e='v'
        for x in ks: e=f"variant_extract({e},{lit(x)})"
        if a[k][0]&3!=b[k][0]&3 or a[k][0]&3==0 and a[k][0]!=b[k][0]: print('DIFF types of the bounds of',k); bad+=1
        h=a[k][0]>>2 if a[k][0]&3==0 else 16
        g={16:'varchar',7:'double',14:'double',15:'blob',20:'uuid',1:'boolean',2:'boolean',11:'date',12:'timestamptz',13:'timestamp',17:'time',18:'timestamp_ns',19:'timestamp_ns'}.get(h)
        key={16:'x',7:'x',14:'x',15:'x',11:"x-date '1970-01-01'",12:'epoch_us(x)',13:'epoch_us(x)',17:'epoch_us(x)',18:'epoch_ns(x)',19:'epoch_ns(x)',20:'x::varchar'}.get(h,'x')
        w=c.sql(f"select min({key}),max({key}) from (select {e}::{g or 'decimal(38,10)' if h!=3 and h not in (4,5,6) else 'bigint'} x from (select v from read_parquet('{f.file_path}')))").fetchall()[0]
        x,y=number(a[k]),number(b[k])
        if h==20: x,y=x.hex(),y.hex(); w=tuple(z.replace('-','') for z in w)
        if h==20: ok=(x,y)==w
        elif h==15 or h==16: ok=x<=w[0] and y>=w[1] and w[0][:len(x)]==x
        else: ok=abs(float(x)-float(w[0]))<=1e-9*abs(float(x)) and abs(float(y)-float(w[1]))<=1e-9*abs(float(y))
        if not ok: print('DIFF bound of',k,h,(x,y),w); bad+=1
# Geometries.
def pt(): return f'{R.randint(-180,180)/2} {R.randint(-90,90)/2}'
def shape():
    r=R.random(); k=R.randint(0,3)
    if r<.05: return 'POINT EMPTY'
    if r<.4: return f'POINT ({pt()})'
    if r<.45: return f'POINT Z ({pt()} {R.randint(1,9)})'
    if r<.5: return f'POINT M ({pt()} {R.randint(1,9)})'
    if r<.7: return 'LINESTRING ('+', '.join(pt() for _ in range(2+k))+')'
    if r<.8: p=pt(); return f'POLYGON (({p}, {pt()}, {pt()}, {p}))'
    if r<.9: return 'MULTIPOINT ('+', '.join(pt() for _ in range(1+k))+')'
    return f'GEOMETRYCOLLECTION (POINT ({pt()}), LINESTRING ({pt()}, {pt()}))'
alone=R.random()<.5
rows=[(i,None if R.random()<.1 else shape(),None if R.random()<.1 else f'POINT ({pt()})' if alone else shape()) for i in range(300)]
def run(x):
    p=subprocess.run([B,'--warehouse',O,'--file','/dev/stdin'],input=x,capture_output=True,text=True)
    if p.returncode: sys.exit('DIFF '+x[:200]+'\n'+p.stderr[:400])
run("create table g (id int, g geometry, h geography('OGC:CRS84','karney'), e geometry('EPSG:3857'))")
q=lambda x:'null' if x is None else f"'{x}'"
run('insert into g values '+', '.join(f'({i},{q(a)},{q(b)},{q(a)})' for i,a,b in rows))
# A table made from it has the same types and values.
run('create table made as select * from g')
if len({subprocess.run([B,'--warehouse',O,f'select g, h, e from {t} order by id'],capture_output=True,text=True).stdout for t in ('g','made')})!=1: print('DIFF the table made from a query'); bad+=1
df=files(O+'/g')[0]; got=c.sql(f"select id,g::varchar,h::varchar,e::varchar from read_parquet('{df.file_path}') order by id").fetchall()
want=c.sql('select * from (values '+', '.join(f'({i},{q(a)}::geometry::varchar,{q(b)}::geometry::varchar,{q(a)}::geometry::varchar)' for i,a,b in rows)+') order by 1').fetchall()
if got!=want: print('DIFF geometries',[z for z in zip(got,want) if z[0]!=z[1]][:2]); bad+=1
pf=str(pq.ParquetFile(df.file_path).schema)
for s in ('Geography(crs=, algorithm=karney)','Geometry(crs=EPSG:3857)'):
    if s not in pf: print('DIFF schema',s); bad+=1
def box(ws):
    xs,ys=[],[]
    for w in ws:
        for p in re.findall(r'(-?[\d.]+) (-?[\d.]+)(?: \d+)?',w or ''): xs.append(float(p[0])); ys.append(float(p[1]))
    return min(xs),min(ys),max(xs),max(ys)
for k,col in ((2,1),(3,2),(4,1)):
    lo,hi=(df.lower_bounds or {}).get(k),(df.upper_bounds or {}).get(k)
    if k==3 and not alone:
        if lo is not None: print('DIFF a box of lines on a globe'); bad+=1
        continue
    x=struct.unpack('<dd',lo[:16])+struct.unpack('<dd',hi[:16])
    if x!=box(r[col] for r in rows): print('DIFF box',k,x,box(r[col] for r in rows)); bad+=1
st=c.sql(f"select path_in_schema,geo_bbox,geo_types from parquet_metadata('{df.file_path}') where geo_types is not null").fetchall()
if len(st)!=3: print('DIFF statistics',st); bad+=1
# Files and row groups whose box a filter misses are skipped.
run('create table h (id int, g geometry)'); near=[(i,f'POINT ({i%7+i//50*40} {i%11})' if i%9 else None) for i in range(300)]
for k in range(0,300,50): run('insert into h values '+', '.join(f'({i},{q(a)})' for i,a in near[k:k+50]))
skipped=0
for _ in range(25):
    x,y=R.randint(-5,250),R.randint(-3,14); w=R.choice([0,3,45]); e=R.choice([f'POINT ({x} {y})',f'LINESTRING ({x} {y}, {x+w} {y+3})','POINT EMPTY'])
    n=R.choice(['','not ']); g=R.choice([f"g && '{e}'::geometry",f"'{e}'::geometry && g"])
    p=subprocess.run([B,'--warehouse',O,'--stats','--file','/dev/stdin'],input=f'select count(*), sum(id) from h where {n}({g})',capture_output=True,text=True); skipped+=int(re.search(r'files_pruned: (\d+)',p.stderr)[1])
    want=c.sql(f"select count(*), sum(id) from (values {', '.join(f'({i},{q(a)}::geometry)' for i,a in near)}) h(id,g) where {n}({g})").fetchall()[0]
    if p.stdout.split('\n')[1].replace('NULL','')!=f"{want[0]},{'' if want[1] is None else want[1]}": print('DIFF',n,g,p.stdout,want); bad+=1
if not skipped: print('DIFF nothing skipped'); bad+=1
print(seen,'bounds of fields,',bad,'different, seed',seed)
if not os.environ.get('KEEP') and not bad: shutil.rmtree(W)
sys.exit(bad>0)
