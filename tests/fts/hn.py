# hn.py ROWS FILES: an Iceberg table hn/lake/hn in the temporary directory, of the public Hacker News comments (ClickHouse's copy), read by ranges from S3.
import sys,os,shutil,io,tempfile,urllib.request,concurrent.futures as cf,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
U='https://datasets-documentation.s3.eu-west-3.amazonaws.com/hackernews/hacknernews.parquet'
N,F=int(sys.argv[1]),int(sys.argv[2]); D=os.path.join(tempfile.gettempdir(),'hn'); os.makedirs(D,exist_ok=True)
def rng(a,b):
    for _ in range(4):
        try: return urllib.request.urlopen(urllib.request.Request(U,headers={'Range':f'bytes={a}-{b-1}'}),timeout=60).read()
        except Exception as e: err=e
    raise err
class Http(io.RawIOBase):
    def __init__(s): s.n=int(urllib.request.urlopen(urllib.request.Request(U,method='HEAD')).headers['Content-Length']); s.p=0
    def readable(s): return True
    def seekable(s): return True
    def seek(s,o,w=0): s.p=o if w==0 else (s.p+o if w==1 else s.n+o); return s.p
    def tell(s): return s.p
    def read(s,k=-1):
        k=s.n-s.p if k<0 else min(k,s.n-s.p); b=rng(s.p,s.p+k) if k else b''; s.p+=k; return b
m=pq.ParquetFile(Http()); md=m.metadata; print(md.num_rows,md.num_row_groups,m.schema_arrow.names,flush=True)
# Row groups from the middle, where comments are long enough and the ids lie together.
groups=[]; rows=0; g=md.num_row_groups//2
while rows<N: groups.append(g); rows+=md.row_group(g).num_rows; g+=1
C=['id','by','time','text','title','score']
def get(g): return pq.ParquetFile(Http()).read_row_group(g,columns=[c for c in C if c in m.schema_arrow.names])
with cf.ThreadPoolExecutor(8) as ex: t=pa.concat_tables(ex.map(get,groups)).slice(0,N)
def plain(c):
    if pa.types.is_binary(c.type) or pa.types.is_large_string(c.type): return c.cast(pa.string())
    if pa.types.is_integer(c.type): return c.cast(pa.int64())
    return c
t=pa.table({n:plain(t[n]) for n in t.column_names}); print(t.schema,t.nbytes,flush=True)
w=D+'/lake'; shutil.rmtree(w,ignore_errors=True); os.makedirs(w)
if os.path.exists(D+'/cat.db'): os.remove(D+'/cat.db')
cat=SqlCatalog('x',uri=f'sqlite:///{D}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
ice=cat.create_table('m.hn',t.schema,location=f'file://{w}/hn',properties={'write.parquet.row-group-limit':'125000'})
k=-(-N//F)
for i in range(F): ice.append(t.slice(i*k,k))
print(sum(os.path.getsize(f'{w}/hn/data/{f}') for f in os.listdir(f'{w}/hn/data')))
