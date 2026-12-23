"""sess.py BIN N SEED [CACHE_MB [TABLE,TABLE]]: many queries on one server, whose caches fill, against DuckDB.
Tables are those of ../remote/lakemk.py in the bucket wh; TPC-H at scale factor 1 is made if there are none."""
import socket
from place import DATA,S3SIM
import sys,subprocess,random,re,os,time,urllib.request,json
B,N,S=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); C=(sys.argv[4:] or ['64'])[0]; T=(sys.argv[5:] or ['lineitem'])[0].split(',')
def port():
    with socket.socket() as k: k.bind(('127.0.0.1',0)); return str(k.getsockname()[1])
P,L=port(),port()
for k in list(os.environ):
    if k.startswith('AWS_') or 'proxy' in k.lower(): del os.environ[k]
import pyarrow as pa
import duckdb
if not os.path.isdir(DATA+'wh/lineitem'): subprocess.run([sys.executable,os.path.dirname(os.path.abspath(__file__))+'/../remote/lakemk.py','tpch:1','wh','1000000'],check=True)
c=duckdb.connect(); c.execute('set threads=2')
def ice(n): return f"read_parquet('{DATA}wh/{n}/data/*.parquet')"
random.seed(S)
F=["l_shipdate >= date '1994-01-01' and l_shipdate < date '1995-01-01'","l_orderkey > 0","l_quantity between 1 and 50","l_orderkey in (1,5,7,4000000,5999974)","l_shipmode in ('MAIL','SHIP')","(l_shipdate < date '1993-01-01' or l_shipdate > date '1998-06-01')","l_partkey in (3, 150000, 77)","l_linenumber <= 2","l_orderkey <> 3","l_discount > 0.09"]
A=["count(*)","sum(l_quantity)","min(l_shipdate)","max(l_comment)","sum(l_extendedprice)","sum(l_extendedprice*(1-l_discount))","max(l_receiptdate)","min(l_partkey)","max(l_shipinstruct)","sum(l_tax)","max(l_suppkey)"]
def q():
    t=random.choice(T); k=random.random()
    if k<.35:
        o=random.randrange(1,6000000); return f"select l_orderkey,l_linenumber,l_comment,l_extendedprice from {t} where l_orderkey between {o} and {o+40}"
    f=random.choice(F) if random.random()<.7 else f"l_partkey = {random.randrange(1,200000)}"
    if random.random()<.4: f=f"({f}) {random.choice(['and','or'])} {random.choice(F)}"
    a=', '.join(random.sample(A,random.randrange(1,4)))
    if k<.6: return f"select l_returnflag, {a} from {t} where {f} group by 1"
    if k<.7: return f"select l_orderkey, l_linenumber, l_extendedprice from {t} where {f} order by l_extendedprice desc, l_orderkey, l_linenumber limit 7"
    return f"select {a} from {t} where {f}"
def norm(rows): return sorted(tuple('' if v is None else (f'{float(v):.6g}' if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?',str(v)) else str(v)) for v in r) for r in rows)
sim=subprocess.Popen([S3SIM,'--port',P,DATA],stdout=subprocess.DEVNULL)
sv=subprocess.Popen([B,'serve','--warehouse','s3://wh','--queries','1','--cache-memory',C,'--listen','127.0.0.1:'+L],env={'PATH':'/usr/bin','AWS_ENDPOINT_URL':f'http://127.0.0.1:{P}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'},stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
bad=0; ms=0
try:
    time.sleep(1)
    for i in range(N):
        s=q(); w=time.time()
        try: raw=urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{L}/v1/query',data=s.encode())).read()
        except urllib.error.HTTPError as e: print('FAIL',s,e.read()[:300]); bad+=1; continue
        ms+=time.time()-w
        tb=pa.ipc.open_stream(raw).read_all(); got=norm(zip(*[x.to_pylist() for x in tb.columns]) if tb.num_columns else [])
        want=norm(c.execute(re.sub(r'\bfrom (orders|li\w*)\b',lambda m:f"from {ice(m[1])} {m[1]}",s)).fetchall())
        if got!=want: print('DIFF',i,s,got[:2],want[:2]); bad+=1
finally:
    sv.terminate(); sv.wait(); sim.kill()
print('cache',C,'seed',S,'queries',N,'bad',bad,'avg ms',round(ms/N*1000))
sys.exit(bool(bad))
