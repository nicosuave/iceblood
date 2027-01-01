"""What the pages of run.py and features.py load: the module, make.py's files as an S3 endpoint with CORS, and a REST catalog of them."""
import json,os,re,sys,threading,time; HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,os.path.join(HERE,'..','sql-compare'))
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from place import TESTS
root=f'{TESTS}/wasm'; web=os.path.join(HERE,'..','..','apps','web'); wasm=dist=''; latency=0
TYPES={'.js':'text/javascript','.html':'text/html','.wasm':'application/wasm'}; seen={'requests':0,'bytes':0}; lock=threading.Lock()
refusals=[] # statuses that the next requests for data get
class Files(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'; disable_nagle_algorithm=True; wbufsize=1<<20
    def log_message(self,*_): pass
    def place(self):
        u=self.path.split('?')[0]
        if u in ('/iceblood.wasm','/js/iceblood.wasm'): return wasm
        if u=='/page.js': return HERE+u
        if u=='/duckdb.js': return dist+u
        if u.startswith('/duckdb/'): return dist+u[7:]
        return web+u if u.startswith('/js/') else root+u
    def answer(self,status,headers={},body=b''):
        self.send_response(status); cors={} if self.path.startswith('/plain/closed') else {'access-control-allow-origin':'*','access-control-allow-headers':'*, authorization','access-control-expose-headers':'*'}
        for k,v in {**cors,'access-control-max-age':'600','cross-origin-opener-policy':'same-origin','cross-origin-embedder-policy':'require-corp','content-length':len(body),**headers}.items(): self.send_header(k,str(v))
        self.end_headers(); self.wfile.write(body); self.wfile.flush()
    def catalog(self):
        u=self.path.split('?')[0][len('/catalog/v1/'):]; m=re.fullmatch(r'namespaces/(\w+)/tables/(\w+)',u); j=lambda s,x: self.answer(s,{'content-type':'application/json'},json.dumps(x).encode())
        if self.headers.get('authorization')!='Bearer letmein': return j(401,{'error':{'message':'no token','type':'NotAuthorizedException','code':401}})
        if u=='config': return j(200,{'defaults':{},'overrides':{}})
        f=m and f'{root}/lake/{m[1]}/{m[2]}/metadata/v1.metadata.json'
        if not f or not os.path.exists(f): return j(404,{'error':{'message':'there is none','type':'NoSuchTableException','code':404}})
        keys={'s3.access-key-id':'x','s3.secret-access-key':'y','s3.region':'us-east-1','s3.endpoint':f'http://{self.headers["host"]}','s3.path-style-access':'true'}
        j(200,{'metadata-location':f's3://lake/{m[1]}/{m[2]}/metadata/v1.metadata.json','metadata':json.load(open(f)),'config':keys})
    def do_OPTIONS(self): time.sleep(latency/1e3); self.answer(204)
    def do_HEAD(self): self.do_GET()
    def do_GET(self):
        if self.path.startswith('/catalog/'): return self.catalog()
        data=self.path.startswith(('/lake/','/plain/'))
        if data:
            time.sleep(latency/1e3)
            with lock: refused=refusals.pop(0) if refusals else 0
            if refused: return self.answer(refused)
        if self.path=='/': return self.answer(200,{'content-type':'text/html'},b'<!doctype html>')
        f=self.place()
        if not os.path.isfile(f): return self.answer(404)
        n=os.path.getsize(f); lo,hi,status=0,n,200; m=re.match(r'bytes=(\d*)-(\d*)$',self.headers.get('range',''))
        if m: status=206; lo,hi=(max(0,n-int(m[2])),n) if m[1]=='' else (int(m[1]),min(int(m[2])+1,n) if m[2] else n)
        h={'accept-ranges':'bytes','etag':f'"{n}"','content-type':TYPES.get(os.path.splitext(f)[1],'application/octet-stream')}
        if m: h['content-range']=f'bytes {lo}-{hi-1}/{n}'
        if self.command=='HEAD': return self.answer(status,{**h,'content-length':hi-lo})
        with open(f,'rb') as x: x.seek(lo); b=x.read(hi-lo)
        if data:
            with lock: seen['requests']+=1; seen['bytes']+=len(b)
        self.answer(status,h,b)
class Server(ThreadingHTTPServer):
    request_queue_size=128
    def handle_error(self,*_): # a page that goes away resets its connections
        if not isinstance(sys.exc_info()[1],ConnectionError): super().handle_error(*_)
def small_stack():
    # WebKit's workers have 512 KB of stack on macOS, and on Linux what the process allows, usually 8 MB. Playwright's driver and the
    # browser inherit the limit, so this comes before them.
    if os.environ.get('BROWSER')=='webkit' and sys.platform=='linux': import resource; resource.setrlimit(resource.RLIMIT_STACK,(512<<10,resource.getrlimit(resource.RLIMIT_STACK)[1]))
def start():
    small_stack(); s=Server(('127.0.0.1',0),Files); threading.Thread(target=s.serve_forever,daemon=True).start(); return f'http://localhost:{s.server_port}'
def browser(pw):
    if os.environ.get('BROWSER') in ('webkit','firefox'): return getattr(pw,os.environ['BROWSER']).launch()
    return pw.chromium.launch(executable_path=os.environ.get('CHROMIUM') or ('/opt/pw-browsers/chromium' if os.path.exists('/opt/pw-browsers/chromium') else None))
def page(pw,here): p=browser(pw).new_page(); p.goto(here+'/'); return p
