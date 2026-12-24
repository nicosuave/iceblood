"""Round trips of small queries through a REST catalog, over a store of its own that logs requests and connections.

usage: rest_trips.py ICEBLOOD [OLD]
Needs pyiceberg. Checks that no query waits more often than its requests depend on each other (settings, tables, manifest lists, manifests,
footers, columns; S3 Tables are requested with the settings), that no byte is fetched twice, and that the connections for all tables are opened while the catalog's settings are on
their way. With OLD, also prints what another build does.
Also checks that the manifests of one table don't wait for the lists of others, nor for each other when there are many."""
import json,os,re,statistics,subprocess,sys,tempfile,threading,time,urllib.parse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
BINS=[os.path.abspath(b) for b in sys.argv[1:3]]; ROOT=tempfile.mkdtemp(prefix='iceblood-rest-trips-'); os.environ['ICEBLOOD_TESTS']=ROOT
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','nested'))
from fx import mk,R,pa
import numpy as np
from pyiceberg.transforms import DayTransform
DELAY=.15; SLOW=[]; LOG=[]; CONNS=[]
class Store(BaseHTTPRequestHandler):
    # Without the first line a body waits 40 ms for the acknowledgement of its headers.
    disable_nagle_algorithm=True; protocol_version='HTTP/1.1'
    def log_message(self,*a): pass
    def setup(self): CONNS.append(time.monotonic()); super().setup()
    def do_GET(self):
        path=urllib.parse.unquote(self.path.split('?')[0]).strip('/'); f=R+path; r=self.headers.get('Range'); came=time.monotonic()
        body=open(f,'rb').read() if os.path.isfile(f) else None; code=206 if r and body is not None else 200 if body is not None else 404; more={}; n=len(body or b''); a,z=0,n-1
        if code==206:
            a,z=r[6:].split('-'); a,z=(max(n-int(z),0),n-1) if a=='' else (int(a),min(int(z or n),n-1)); more={'Content-Range':f'bytes {a}-{z}/{n}'}
        LOG.append((came,path,a,z)); time.sleep(DELAY*(1+any(re.search(x,path) for x in SLOW))); body=(body or b'')[a:z+1]; self.send_response(code)
        for k,v in {'Content-Length':len(body),'ETag':'"1"',**more}.items(): self.send_header(k,str(v))
        self.end_headers(); self.wfile.write(body)
class Server(ThreadingHTTPServer): request_queue_size=256; daemon_threads=True; handle_error=lambda *a: None
srv=Server(('127.0.0.1',0),Store); threading.Thread(target=srv.serve_forever,daemon=True).start(); AT=f'http://127.0.0.1:{srv.server_port}'
ENV={'PATH':os.environ['PATH'],'HOME':ROOT,'AWS_ENDPOINT_URL':AT,'AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1','TZ':'UTC'}
INIT=ROOT+'/init.sql'; open(INIT,'w').write(f"ATTACH '' AS l (TYPE iceberg, URI '{AT}/cat', AUTHORIZATION_TYPE 'none');\n")
# Two catalogs that sign for S3 Tables: one keeps its tables under the ARN of the table bucket, as AWS documents, the other elsewhere.
ARN='arn:aws:s3tables:us-east-1:123456789012:bucket/b'
def s3_tables(name,prefix):
    at=R+f'{name}/v1/'; os.makedirs(os.path.dirname(at+prefix),exist_ok=True); os.symlink(R+'cat/v1',at+prefix); open(at+'config','w').write(json.dumps({'defaults':{},'overrides':{'prefix':urllib.parse.quote(prefix,safe='')}}))
    open(INIT,'a').write(f"ATTACH '{ARN}' AS {name} (TYPE iceberg, URI '{AT}/{name}', AUTHORIZATION_TYPE 'sigv4', SIGV4_SERVICE 's3tables', SIGV4_REGION 'us-east-1');\n")

def publish(t):
    at=R+'cat/v1/namespaces/d/tables/'; os.makedirs(at,exist_ok=True); open(R+'cat/v1/config','w').write('{"defaults":{},"overrides":{}}')
    open(at+t.name()[-1],'w').write(json.dumps({'metadata-location':t.metadata_location,'metadata':json.load(open(R+t.metadata_location[5:])),'config':{}}))
DAY=86400*10**6; T0=1735689600*10**6; stamp=lambda x: pa.array(x,pa.timestamp('us','UTC')); g=np.random.default_rng(5)
def wide(cols,n): return pa.table({**cols,**{f'p{i}':pa.array(g.integers(0,1<<40,n)) for i in range(12)}})
# One large file and three small ones. A few rows are years older than their neighbours, so by its bounds a page has few of the last day.
N=1200000; ts=np.sort(T0+g.integers(0,30*DAY,N))+g.integers(-DAY//12,DAY//12,N); old=g.random(N)<.0005; ts[old]=T0-g.integers(0,9000*DAY,old.sum()); late=ts+g.integers(0,10**10,N)
for k in range(3):
    tab=wide({'a_ts':stamp(ts+k),'b_ts':stamp(late+k)},N); t=mk(f'f{k}',tab.slice(0,0),props={'write.parquet.row-group-limit':'300000','write.parquet.page-row-limit':'1000'}); t.append(tab)
    for i in range(3): t.append(tab.slice(N-2000+i*500,500))
    publish(t)
# A file a day, each a single row group whose times fill a dictionary before they are written plain.
M=200000; days=[wide({'ts':stamp(T0+d*DAY+g.integers(0,DAY,M))},M) for d in range(4)]; t=mk('days',days[0].slice(0,0),[('ts',DayTransform(),'day')],{'write.parquet.page-row-limit':'2000'})
for d in days: t.append(d)
publish(t)
# Page indexes of 0.6 MB, for bounds as long as these texts and short pages, where the manifest lets one expect much less.
K=100000; when=np.sort(T0+g.integers(0,30*DAY,K)); some=wide({'ts':stamp(when),**{f't{i}':pa.array([f'{i:040}{x:020}' for x in g.integers(0,1<<60,K)]) for i in range(40)}},K)
t=mk('texts',some.slice(0,0),props={'write.parquet.row-group-limit':'50000','write.parquet.page-row-limit':'1000','write.parquet.page-size-bytes':'4000','write.parquet.dict-size-bytes':'1000'}); t.append(some); publish(t)
# Six tables with 72 manifests, and one with 110: more than a single loop's share of the connections.
few=pa.table({'a':pa.array(range(10),pa.int64()),'b':pa.array(range(10),pa.int64())})
for name,k in [*((f'm{i}',12) for i in range(6)),('m',110)]:
    t=mk(name,few.slice(0,0))
    for i in range(k): t.append(few)
    publish(t)
s3_tables('s3t',ARN); s3_tables('other','elsewhere')
TO=T0+30*DAY-DAY//48; at="timestamptz '2025-01-30 23:30:00+00'"
one=lambda k,c='l': f"select 'f{k}' t,max(a_ts) a,max(b_ts) b,count(*) n from {c}.d.f{k} where a_ts>={at}-interval '24 hours' and a_ts<={at}"
def answer(k):
    # The small files repeat rows of the large one.
    some=np.concatenate([np.arange(N),np.arange(N-2000,N-500)]); a=ts[some]+k; hit=(a>=TO-DAY)&(a<=TO); return f'f{k}',int(a[hit].max()),int((late[some]+k)[hit].max()),int(hit.sum())
us=lambda s: int(np.datetime64(s.replace('+00',''),'us').astype('int64')); whole=max(int(np.asarray(d['ts'].cast(pa.int64())).max()) for d in days)
def rows(out): return sorted(tuple(us(x) if '-' in x else int(x) if x.isdigit() else x for x in l.split(',')) for l in out.strip().split('\n')[1:])
bad=0
def check(name,got,want,quiet=False):
    global bad; ok=got==want; bad+=not (ok or quiet); print('ok  ' if ok else 'old ' if quiet else 'BAD ',name,got if ok else f'{got}, not {want}',flush=True)
for j,b in enumerate(BINS):
    for name,q,want,waits,tables in ('three tables',' union all '.join(map(one,range(3))),[answer(k) for k in range(3)],6,3),('one table',one(0),[answer(0)],6,1),('three S3 tables',' union all '.join(one(k,'s3t') for k in range(3)),[answer(k) for k in range(3)],5,4),('S3 tables elsewhere',' union all '.join(one(k,'other') for k in range(3)),[answer(k) for k in range(3)],6,4),('max of a day a file','select max(ts) from l.d.days',[(whole,)],5,1),('long page indexes',"select max(ts),count(*) from l.d.texts where ts>=timestamptz '2025-01-06 00:00:00+00'",[(int(when.max()),int((when>=T0+5*DAY).sum()))],5,1):
        LOG.clear(); CONNS.clear(); r=subprocess.run([b,'--init',INIT,'--workers','4',q],capture_output=True,text=True,env=ENV)
        if r.returncode: sys.exit(r.stderr)
        # Requests that go out before the first of them can be answered are one wait.
        log=sorted(LOG); n=0; last=0; twice=0; seen={}
        for t,p,a,z in log:
            if t-last>DELAY*.98: n+=1; last=t
            twice+=sum(max(0,min(z,y)-max(a,x)+1) for x,y in seen.get(p,[])); seen.setdefault(p,[]).append((a,z))
        early=sum(c<log[0][0]+DELAY*(.9 if 'S3' in name else 1.9) for c in CONNS)
        check(f'{name}: answer',rows(r.stdout),want,j>0); check(f'{name}: waits',n,waits,j>0); check(f'{name}: bytes fetched twice',twice,0,j>0); check(f'{name}: connections until the tables came',early,tables,j>0)
    # One table's list takes twice as long, and the manifests of another. Neither waits for the other: footers come after 3 delays, not 4.
    LOG.clear(); SLOW[:]=['f0/metadata/snap-','f1/metadata/.*-m[0-9]+.avro']; r=subprocess.run([b,'--init',INIT,'--workers','4',' union all '.join(map(one,range(3)))],capture_output=True,text=True,env=ENV); SLOW.clear()
    if r.returncode: sys.exit(r.stderr)
    first=lambda x: min(t for t,p,*_ in LOG if re.search(x,p))
    check('slow list, slow manifests: answer',rows(r.stdout),[answer(k) for k in range(3)],j>0); check('slow list, slow manifests: delays until the footers',int((first('parquet$')-first('/snap-'))/DELAY),3,j>0)
    # Their manifests are small, so all of them go out together: a filter on two columns keeps the query from being answered from the lists.
    for name,q,want,ms in ('six tables with 72 manifests',' union all '.join(f"select 'm{i}' t,count(*) n from l.d.m{i} where a+b<4" for i in range(6)),[(f'm{i}',24) for i in range(6)],72),('one table with 110 manifests',"select 'm' t,count(*) n from l.d.m where a+b<4",[('m',220)],110):
        LOG.clear(); r=subprocess.run([b,'--init',INIT,'--workers','64',q],capture_output=True,text=True,env=ENV)
        if r.returncode: sys.exit(r.stderr)
        log=sorted(t for t,p,*_ in LOG if re.search('-m[0-9]+.avro$',p)); check(f'{name}: answer',rows(r.stdout),want,j>0); check(f'{name}: manifests',len(log),ms,j>0); check(f'{name}: delays between the first and the last of them',int((log[-1]-log[0])/DELAY),0,j>0)
sys.exit(bad>0)
