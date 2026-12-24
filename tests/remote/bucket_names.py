"""bucket_names.py ICEBLOOD [OLD]: a query over six tables of a REST catalog, each in a bucket with a host name of its own, as S3 Tables has
them. A DNS server of this script takes DELAY to answer. Checks the answer, that each name is looked up once, and that the lookups run side
by side: they may take the time of three, since tables whose answers come later can need a second round. Needs pyiceberg, Linux and root: it
mounts over /etc/resolv.conf in a namespace. With OLD, also prints what another build does."""
import json,os,socket,statistics,struct,subprocess,sys,tempfile,threading,time,urllib.parse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
BINS=[os.path.abspath(b) for b in sys.argv[1:3]]; ROOT=tempfile.mkdtemp(prefix='iceblood-bucket-names-'); os.environ['ICEBLOOD_TESTS']=ROOT
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','nested'))
from fx import cat,R,pa
TABLES=6; DELAY=.02; ZONE='region.example'; IP='127.0.0.54'; ASKED=[]
def serve(sock):
    while True:
        q,peer=sock.recvfrom(4096); at,labels=12,[]
        while q[at]: labels.append(q[at+1:at+1+q[at]].decode().lower()); at+=q[at]+1
        end=at+5; kind=struct.unpack('>H',q[at+1:at+3])[0]; name='.'.join(labels); known=name.endswith('.'+ZONE); ASKED.append((name,kind))
        answer=b'\xc0\x0c'+struct.pack('>HHIH4s',1,1,5,4,socket.inet_aton('127.0.0.1')) if known and kind==1 else b''
        # Each question is answered DELAY after it came, whatever else is asked.
        threading.Timer(DELAY,sock.sendto,(q[:2]+struct.pack('>HHHHH',0x8180 if known else 0x8183,1,bool(answer),0,0)+q[12:end]+answer,peer)).start()
sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); sock.bind((IP,53)); threading.Thread(target=serve,args=(sock,),daemon=True).start()
class Store(BaseHTTPRequestHandler):
    disable_nagle_algorithm=True; protocol_version='HTTP/1.1'
    def log_message(self,*a): pass
    def do_GET(self):
        path=urllib.parse.unquote(self.path.split('?')[0]).strip('/'); host=self.headers['Host'].split('.')[0]; f=R+(host+'/' if host[0]=='b' else '')+path; r=self.headers.get('Range')
        body=open(f,'rb').read() if os.path.isfile(f) else None; code=206 if r and body is not None else 200 if body is not None else 404; more={}; n=len(body or b''); a,z=0,n-1
        if code==206:
            a,z=r[6:].split('-'); a,z=(max(n-int(z),0),n-1) if a=='' else (int(a),min(int(z or n),n-1)); more={'Content-Range':f'bytes {a}-{z}/{n}'}
        time.sleep(DELAY); body=(body or b'')[a:z+1]; self.send_response(code)
        for k,v in {'Content-Length':len(body),'ETag':'"1"',**more}.items(): self.send_header(k,str(v))
        self.end_headers(); self.wfile.write(body)
class Server(ThreadingHTTPServer): request_queue_size=256; daemon_threads=True; handle_error=lambda *a: None
srv=Server(('127.0.0.1',0),Store); threading.Thread(target=srv.serve_forever,daemon=True).start(); PORT=srv.server_port
at=R+'cat/v1/namespaces/d/tables/'; os.makedirs(at); open(R+'cat/v1/config','w').write('{"defaults":{},"overrides":{}}')
for k in range(TABLES):
    tab=pa.table({'a':pa.array(range(k,k+1000))}); t=cat.create_table(f'd.t{k}',tab.schema,location=f's3://b{k}/t'); t.append(tab)
    open(at+f't{k}','w').write(json.dumps({'metadata-location':t.metadata_location,'metadata':json.load(open(R+t.metadata_location[5:])),'config':{}}))
conf=ROOT+'/resolv.conf'; open(conf,'w').write(f'nameserver {IP}\n'); init=ROOT+'/init.sql'; open(init,'w').write(f"ATTACH '' AS l (TYPE iceberg, URI 'http://127.0.0.1:{PORT}/cat', AUTHORIZATION_TYPE 'none');\nCREATE SECRET s (TYPE s3, KEY_ID 'x', SECRET 'y', REGION 'us-east-1', ENDPOINT '{ZONE}:{PORT}', URL_STYLE 'vhost', USE_SSL false);\n")
env={'PATH':os.environ['PATH'],'HOME':ROOT,'AWS_REGION':'us-east-1','TZ':'UTC'}; sql=' union all '.join(f'select {k} t,sum(a) s from l.d.t{k}' for k in range(TABLES)); want=[f'{k},{sum(range(k,k+1000))}' for k in range(TABLES)]
bad=0
def spans(s): return [s]+[x for c in s['spans'] for x in spans(c)]
for j,b in enumerate(BINS):
    took,looked=[],[]
    for _ in range(7):
        ASKED.clear(); out=ROOT+'/profile'; start=time.time()
        r=subprocess.run(['unshare','-m','sh','-c','mount --bind "$0" /etc/resolv.conf && exec "$@"',conf,b,'--workers','4','--init',init,'--profile-output',out,sql],env=env,capture_output=True,text=True); took.append(time.time()-start)
        if r.returncode: sys.exit(r.stderr)
        got=sorted(r.stdout.strip().split('\n')[1:]); ls=[x for t in json.loads(open(out).read().split('\n')[0])['spans'] for x in spans(t) if x['name']=='look up' and ZONE in x['attributes']['server.address']]
        looked.append((max(x['start_ns']+x['elapsed_ns'] for x in ls)-min(x['start_ns'] for x in ls))/1e9)
        ok=got==want and len(ls)==TABLES and len(ASKED)==len(set(ASKED))
        if not ok: bad+=j==0; print('BAD ' if j==0 else 'old ',got,len(ls),'lookups',len(ASKED),'packets')
    mid=statistics.median(looked); late=mid>DELAY*3; bad+=late and j==0
    print('ok  ' if not late else 'old ' if j else 'BAD ',f'{TABLES} names looked up in {mid*1e3:.0f} ms, query {statistics.median(took)*1e3:.0f} ms')
sys.exit(bad>0)
