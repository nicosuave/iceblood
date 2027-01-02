"""A strict Iceberg REST catalog and an S3 store that checks signatures, over the tables of ../remote/lakemk.py in the bucket wh.
restcat.py PORT MODE ; MODE is flags joined by '+':
  oauth, token, sigv4: the credentials it takes   chunked, gzip, close: how answers are sent
  tablecfg, vended: where a table's keys are      prefix: the catalog has a prefix with odd letters
  endpoint: keys have an address to renew them    silent: nobody says when keys and tokens run out
  expire: a token is good for two requests
LIFE and TLIFE in the environment are the seconds that keys and tokens last, SLOW the seconds that a read takes.
Counts of what was asked are left in restcat.PORT, beside the tables."""
from place import DATA,TESTS
import sys,json,gzip,os,re,time,threading,secrets,hashlib
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import unquote,parse_qs,urlsplit,parse_qsl
from botocore.auth import SigV4Auth,S3SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
PORT=int(sys.argv[1]); M=set(sys.argv[2].split('+')); R=DATA+'wh/'
LIFE=float(os.environ.get('LIFE','0')); TLIFE=float(os.environ.get('TLIFE','0')); SLOW=float(os.environ.get('SLOW','0')); CNT={}
def cnt(k): CNT[k]=CNT.get(k,0)+1; open(f'{TESTS}/restcat.{PORT}','w').write(json.dumps(CNT))
TOK={}; N=[0]
TT={}
KEYS={}  # access key -> (secret, token, prefix)
CATK=('AKIACATALOG','catsecret')
class H(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(s,*a): pass
    def out(s,code,obj,hdr={}):
        b=obj if isinstance(obj,bytes) else json.dumps(obj).encode()
        s.send_response(code)
        if 'gzip' in M and 'gzip' in s.headers.get('Accept-Encoding',''): b=gzip.compress(b); s.send_header('Content-Encoding','gzip')
        for k,v in hdr.items(): s.send_header(k,v)
        s.send_header('Content-Type','application/json')
        if 'chunked' in M:
            s.send_header('Transfer-Encoding','chunked'); s.end_headers()
            for i in range(0,len(b),7777): c=b[i:i+7777]; s.wfile.write(b'%x;x=1\r\n'%len(c)+c+b'\r\n')
            s.wfile.write(b'0\r\nX-T: 1\r\n\r\n')
        elif 'close' in M: s.send_header('Connection','close'); s.end_headers(); s.wfile.write(b); s.close_connection=True
        else: s.send_header('Content-Length',str(len(b))); s.end_headers(); s.wfile.write(b)
    def err(s,c,t,m): print('ERR',c,s.path,m,flush=True); s.out(c,{'error':{'message':m,'type':t,'code':c}})
    def sig(s,sec,service,cls,body=b''):
        a=s.headers.get('Authorization',''); m=re.match(r'AWS4-HMAC-SHA256 Credential=([^/]+)/(\d+)/([^/]+)/([^/]+)/aws4_request, SignedHeaders=([^,]+), Signature=(\w+)',a)
        if not m or m[4]!=service: return False
        r=AWSRequest(s.command,f'http://{s.headers["Host"]}{s.path}',data=body); names=m[5].split(';')
        au=cls(Credentials(m[1],sec),service,m[3]); r.context['timestamp']=s.headers['x-amz-date']
        for h in names: r.headers[h]=s.headers[h]
        if 'x-amz-content-sha256' in r.headers: del r.headers['x-amz-content-sha256']
        r.headers['X-Amz-Content-SHA256']=s.headers['x-amz-content-sha256']
        cr=au.canonical_request(r); sts=au.string_to_sign(r,cr); ok=au.signature(sts,r)==m[6]
        if not ok: print('BADSIG',cr,flush=True)
        return ok
    def do_POST(s):
        b=s.rfile.read(int(s.headers['Content-Length'])).decode(); f=parse_qs(b); print('POST',s.path,flush=True)
        if f.get('client_id')!=['me@x'] or f.get('client_secret')!=['p&w=1:2'] or f.get('scope')!=['PRINCIPAL_ROLE:ALL']: return s.out(401,{'error':'invalid_client','error_description':'no'})
        t=secrets.token_hex(8); TOK[t]=2 if 'expire' in M else 10**9; TT[t]=time.time()+TLIFE if TLIFE else 1e18; cnt('tokens'); s.out(200,{'access_token':t,'token_type':'bearer',**({} if 'silent' in M else {'expires_in':int(TLIFE) or 3600})})
    def do_GET(s):
        u=urlsplit(s.path); q=dict(parse_qsl(u.query))
        if not u.path.startswith('/cat/'): return s.s3(u)
        print('GET',s.path,flush=True)
        if 'oauth' in M or 'token' in M:
            t=s.headers.get('Authorization','')[7:]
            if 'token' in M and t!='tok123' or 'oauth' in M and (TOK.get(t,0)<=0 or TT[t]<time.time()): return s.err(401,'NotAuthorizedException','bad token')
            if 'oauth' in M: TOK[t]-=1
        if 'sigv4' in M and not s.sig(CATK[1],'glue',SigV4Auth): return s.err(403,'Forbidden','bad signature')
        p=u.path[len('/cat/v1/'):]
        if p=='config': 
            if q.get('warehouse')!='my wh/1': return s.err(400,'BadRequest','warehouse')
            return s.out(200,{'defaults':{'x':'1'},'overrides':{'prefix':'arn:aws:x/y z'} if 'prefix' in M else {}})
        if 'prefix' in M:
            e='arn:aws:x/y%20z/'
            if not p.startswith(e): return s.err(404,'NoSuch','prefix '+p)
            p=p[len(e):]
        ps=p.split('/')
        if ps==['namespaces']: 
            t=q.get('pageToken'); return s.out(200,{'namespaces':[['lake','d']],'next-page-token':'a b'} if not t else {'namespaces':[['z']],'next-page-token':None})
        if unquote(ps[1])!='lake\x1fd': return s.err(404,'NoSuchNamespaceException','ns '+ps[1])
        if len(ps)==3: return s.out(200,{'identifiers':[{'namespace':['lake','d'],'name':n} for n in sorted(os.listdir(R)) if n.startswith('li')]})
        n=unquote(ps[3]); d=R+n+'/metadata/'
        if '/' in n or not os.path.isdir(d): return s.err(404,'NoSuchTableException',f'Table does not exist: {n}')
        md=json.load(open(d+'v1.metadata.json')); c={}
        r={'metadata-location':md['location']+'/metadata/v1.metadata.json','metadata':md,'config':c}
        def key(pre): 
            k='AK'+secrets.token_hex(6).upper(); KEYS[k]=(secrets.token_hex(12),'st/'+secrets.token_hex(9),pre,time.time()+(LIFE or 3600)); x=KEYS[k]; cnt('keys'); ex={'s3.session-token-expires-at-ms':str(int(x[3]*1000))} if 'silent' not in M else {}
            return {'s3.access-key-id':k,'s3.secret-access-key':x[0],'s3.session-token':x[1],'s3.endpoint':f'http://127.0.0.1:{PORT}','s3.region':'auto','s3.path-style-access':'true',**ex,**({'client.refresh-credentials-endpoint':'v1/namespaces/lake%1Fd/tables/'+n+'/credentials'} if 'endpoint' in M else {})}
        if s.headers.get('X-Iceberg-Access-Delegation')=='vended-credentials':
            if 'tablecfg' in M: c.update(key(n+'/'))
            if 'vended' in M: r['storage-credentials']=[{'prefix':md['location']+'/data','config':key(n+'/data')},{'prefix':md['location'],'config':key(n+'/')}]
        if len(ps)==5: cnt('refresh'); return s.out(200,{'storage-credentials':r['storage-credentials']})
        tag='"'+hashlib.sha256(json.dumps(md).encode()).hexdigest()+'"'
        if s.headers.get('If-None-Match')==tag: cnt('unchanged'); s.send_response(304); s.send_header('ETag',tag); s.end_headers(); return
        s.out(200,r,{'ETag':tag})
    def s3(s,u):
        m=re.search(r'Credential=([^/]+)/',s.headers.get('Authorization','')); k=KEYS.get(m[1]) if m else None
        p=unquote(u.path)
        if not k or s.headers.get('x-amz-security-token')!=k[1] or not p.startswith('/wh/'+k[2]) or not s.sig(k[0],'s3',S3SigV4Auth): return s.err(403,'x','s3 '+p)
        if k[3]<time.time(): cnt('expired'); return s.err(400,'ExpiredToken','late '+p)
        time.sleep(SLOW); cnt('read'); N[0]+=1; f=open(DATA+p[1:],'rb'); sz=os.fstat(f.fileno()).st_size; a,b=0,sz; g=s.headers.get('Range')
        if g: x,y=g[6:].split('-'); a,b=(sz-int(y),sz) if not x else (int(x),min(int(y or sz)+1,sz))
        f.seek(a); s.send_response(206 if g else 200); s.send_header('Content-Length',str(b-a)); g and s.send_header('Content-Range',f'bytes {a}-{b-1}/{sz}'); s.end_headers()
        if s.command=='GET': s.wfile.write(f.read(b-a))
    do_HEAD=do_GET
ThreadingHTTPServer(('127.0.0.1',PORT),H).serve_forever()
