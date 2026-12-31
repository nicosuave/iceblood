# searchbench_make.py DIR [GROUPS] [first|spread]: a sample of SearchBench's logs, DIR/logs.parquet, read by ranges from its public bucket:
# GROUPS (default 16) of the 1,624 row groups of its first billion rows, 23 MB and 615,000 rows each, with every column.
# `spread` (default) takes them at even distances, so that the 29 minutes of the original and all of its kinds of rows are there; `first` takes the
# first ones, as SearchBench's own small sizes do, which are 1 second of logs each.
import io,os,sys,time,urllib.request,concurrent.futures as cf,pyarrow.parquet as pq
U='https://public-pme.s3.eu-west-3.amazonaws.com/text_bench/part_000.parquet'
D=sys.argv[1]; N=int(sys.argv[2]) if len(sys.argv)>2 else 16; first=sys.argv[3:]==['first']; os.makedirs(D,exist_ok=True); out=D+'/logs.parquet'
def ranged(a,b):
    for wait in (1,3,9,0):
        try: return urllib.request.urlopen(urllib.request.Request(U,headers={'Range':f'bytes={a}-{b-1}'}),timeout=120).read()
        except OSError as e: err=e; time.sleep(wait)
    raise err
SIZE=int(urllib.request.urlopen(urllib.request.Request(U,method='HEAD'),timeout=60).headers['Content-Length'])
class Http(io.RawIOBase):
    def __init__(s): s.p=0; s.read_bytes=0
    def readable(s): return True
    def seekable(s): return True
    def seek(s,o,w=0): s.p=o if w==0 else (s.p if w==1 else SIZE)+o; return s.p
    def tell(s): return s.p
    def read(s,k=-1):
        k=SIZE-s.p if k<0 else min(k,SIZE-s.p); b=ranged(s.p,s.p+k) if k else b''; s.p+=k; s.read_bytes+=k; return b
meta=pq.ParquetFile(Http()).metadata; G=meta.num_row_groups; groups=[i if first else i*G//N for i in range(N)]
def get(g): return pq.ParquetFile(Http(),metadata=meta).read_row_group(g)
rows=0; w=None
# In their order and one part at a time, so that memory holds a few groups only.
with cf.ThreadPoolExecutor(2) as ex:
    for i in range(0,N,2):
        for t in ex.map(get,groups[i:i+2]):
            w=w or pq.ParquetWriter(out+'.part',t.schema,compression='zstd'); w.write_table(t); rows+=t.num_rows
w.close(); os.replace(out+'.part',out); print(rows,'rows,',round(os.path.getsize(out)/1e6),'MB,','groups',groups)
