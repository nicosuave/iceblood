"""Strict stand-in for Google Cloud Storage, Azure Blob, their token servers, a REST catalog that vends their temporary
credentials, and a redirecting web server. Data come from a local copy of the lake.
strict.py PORT ; settings by environment: LIFE (s a token lasts), SLOW (s a read), CUT (every nth body is cut), HANG (every nth read hangs), FAIL (every nth gets 503)"""
from place import T
import sys,json,os,re,time,secrets,hashlib,hmac,base64,threading,glob
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import unquote,parse_qs,urlsplit,parse_qsl,quote
from email.utils import parsedate_to_datetime
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import padding
PORT=int(sys.argv[1]); E=os.environ; f=lambda k:float(E.get(k,0))
LIFE,SLOW=f('LIFE') or 3600,f('SLOW'); CUT,HANG,FAIL=int(f('CUT')),int(f('HANG')),int(f('FAIL'))
ROOT=T+'/lake/'   # gs/ and az/ below
PUB=serialization.load_pem_public_key(open(T+'/sa.pub','rb').read())
AK='devstoreaccount1'; KEY=base64.b64encode(b'k'*64).decode()
W='WRITE' in E; TOK={}; CNT={}; L=threading.Lock(); N=[0]
def cnt(k):
    with L: CNT[k]=CNT.get(k,0)+1; open(f'{T}/strict.{PORT}','w').write(json.dumps(CNT,sort_keys=True))
def new(kind,scope=''): t=kind+'.'+secrets.token_hex(8); TOK[t]=(time.time()+LIFE,kind,scope); cnt('new_'+kind); return t
def b64(s): return base64.urlsafe_b64decode(s+'='*(-len(s)%4))
class H(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(s,*a): pass
    def out(s,code,b=b'',hdr={}):
        if not isinstance(b,bytes): b=json.dumps(b).encode()
        if code>=400: cnt(f'e{code}'); print(code,s.command,s.path[:200],b[:200],flush=True)
        s.send_response(code); [s.send_header(k,v) for k,v in hdr.items()]; s.send_header('Content-Length',str(len(b))); s.end_headers()
        if s.command!='HEAD': s.wfile.write(b)
    def do_POST(s):
        b=s.rfile.read(int(s.headers['Content-Length'])).decode(); q={k:v[0] for k,v in parse_qs(b,strict_parsing=True).items()}
        if s.path=='/te%20n/oauth2/v2.0/token':
            if q.get('scope')!='https://storage.azure.com/.default' or q.get('client_id')!='cl/1' or q.get('grant_type')!='client_credentials': return s.out(400,{'error':'bad'})
            if q.get('client_secret')!='s&c=' and not (q.get('client_assertion')==open(T+'/fed').read().strip() and q['client_assertion_type']=='urn:ietf:params:oauth:client-assertion-type:jwt-bearer'): return s.out(401,{'error':'invalid_client'})
            return s.out(200,{'token_type':'Bearer','expires_in':int(LIFE),'access_token':new('azure')})
        s.out(404)
    def do_PUT(s):
        s.sent=s.rfile.read(int(s.headers['Content-Length'])); u=urlsplit(s.path)
        return s.google(u) if u.path.startswith('/gs/') else s.azure(u)
    do_DELETE=do_PUT
    def write(s,root,name):
        "Google's and Azure's rules for one-request uploads, each strict about the other's headers"
        g=root.startswith('gs'); h=s.headers; fn=T+'/written/'+root+name[5:]; assert name.startswith('lake/') and '\\' not in name; new=h.get('x-goog-if-generation-match' if g else 'If-None-Match')
        assert new in ((None,'0') if g else (None,'*')) and h.get('If-None-Match' if g else 'x-goog-if-generation-match') is None and not any(k.lower().startswith('x-amz') for k in h)
        with L: N[0]+=1; n=N[0]
        cnt(s.command); time.sleep(SLOW)
        if FAIL and n%FAIL==0: return s.out(503,b'busy')
        with L:
            there=os.path.exists(fn)
            if s.command=='DELETE':
                if not g: assert h['x-ms-delete-snapshots']=='include'
                if there: os.remove(fn)
                c=(204 if g else 202) if there else 404; b=b''
            else:
                if not g: assert h['x-ms-blob-type']=='BlockBlob'
                if new and there: c,b=(412,b'<Error><Code>PreconditionFailed</Code></Error>') if g else (409,b'<Error><Code>BlobAlreadyExists</Code></Error>')
                else: os.makedirs(os.path.dirname(fn),exist_ok=True); open(fn+'~','wb').write(s.sent); os.rename(fn+'~',fn); c,b=200 if g else 201,b''
        if CUT and n%CUT==0: cnt('cutwrite'); s.close_connection=True; s.connection.shutdown(2); return   # done, but nobody hears of it
        s.out(c,b)
    def do_GET(s):
        u=urlsplit(s.path); p=u.path
        if p=='/computeMetadata/v1/instance/service-accounts/default/token':
            if s.headers.get('Metadata-Flavor')!='Google': return s.out(403)
            return s.out(200,{'access_token':new('google'),'expires_in':int(LIFE),'token_type':'Bearer'})
        if p=='/msi':
            q=dict(parse_qsl(u.query))
            if s.headers.get('X-IDENTITY-HEADER')!='hh' or q!={'api-version':'2019-08-01','resource':'https://storage.azure.com/'}: return s.out(400)
            return s.out(200,{'access_token':new('azure'),'expires_on':str(int(time.time()+LIFE)),'resource':'x','token_type':'Bearer'})
        if p.startswith('/cat/'): return s.cat(p,dict(parse_qsl(u.query)))
        if p.startswith('/web/') or p.startswith('/cdn/'): return s.web(u)
        if p.startswith('/gs/'): return s.google(u)
        if p.startswith('/az/'): return s.azure(u)
        s.out(404)
    do_HEAD=do_GET
    def google(s,u):
        a=s.headers.get('Authorization',''); t=a[7:]
        if t.count('.')==2:
            h,c,g=t.split('.')
            try: PUB.verify(b64(g),(h+'.'+c).encode(),padding.PKCS1v15(),hashes.SHA256())
            except Exception as e: return s.out(401,b'bad jwt')
            hh,cc=json.loads(b64(h)),json.loads(b64(c)); now=time.time()
            ok=hh=={'alg':'RS256','typ':'JWT','kid':'kid1'} and cc['iss']==cc['sub']=='sa@x.iam.gserviceaccount.com' and 'devstorage.read_write' in cc['scope'] and abs(cc['iat']-now)<3600 and cc['exp']-cc['iat']<=3600 and cc['exp']>now
            cnt('jwt')
        else: k=TOK.get(t); ok=k and k[1]=='google' and k[0]>time.time() and unquote(u.path).startswith('/gs/'+k[2])
        if not ok: return s.out(401,b'<Error>expired</Error>')
        s.serve('gs/lake/',unquote(u.path)[len('/gs/'):],u)
    def azure(s,u):
        q=dict(parse_qsl(u.query,keep_blank_values=True)); a=s.headers.get('Authorization',''); p=unquote(u.path)
        if s.headers.get('x-ms-version')!='2023-11-03' and 'sv' not in q: return s.out(400,b'version')
        if a.startswith('Bearer '): k=TOK.get(a[7:]); ok=k and k[1]=='azure' and k[0]>time.time()
        elif a.startswith('SharedKey '):
            g=lambda n:s.headers.get(n,'')
            assert abs(parsedate_to_datetime(g('x-ms-date')).timestamp()-time.time())<900
            x=''.join(f'{k}:{s.headers[k]}\n' for k in sorted(k.lower() for k in s.headers if k.lower().startswith('x-ms-')))
            t='\n'.join([s.command]+[('' if (n,g(n))==('Content-Length','0') else g(n)) for n in ['Content-Encoding','Content-Language','Content-Length','Content-MD5','Content-Type','Date','If-Modified-Since','If-Match','If-None-Match','If-Unmodified-Since','Range']])+'\n'+x+f'/{AK}{u.path}'+''.join(f'\n{k.lower()}:{q[k]}' for k in sorted(q))
            ok=a==f'SharedKey {AK}:'+base64.b64encode(hmac.new(base64.b64decode(KEY),t.encode(),hashlib.sha256).digest()).decode(); cnt('sharedkey')
        elif 'sig' in q: k=TOK.get(q['sig']); ok=k and k[1]=='sas' and k[0]>time.time() and p.startswith('/az/'+k[2]) and q['se']==time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime(k[0]))
        else: ok=False
        if not ok: return s.out(403,b'AuthenticationFailed')
        s.serve('az/lake/',p[len('/az/'):],u,'If-Match')
    def web(s,u):
        p=unquote(u.path); 
        if s.headers.get('Authorization') or 'x-amz-date' in s.headers: cnt('LEAK')
        if p.startswith('/web/'):
            cnt('redirect'); t=new('cdn'); hop=int(dict(parse_qsl(u.query)).get('hop',0))
            if hop<2: return s.out(302,b'moved',{'Location':f'?hop={hop+1}'})
            return s.out([301,302,303,307,308][N[0]%5],b'moved',{'location':f'/cdn/{quote(p[5:])}?t={t}#x'})
        k=TOK.get(dict(parse_qsl(u.query)).get('t'))
        if not k or k[0]<time.time(): return s.out(403,b'late')
        s.serve('gs/lake/',p[5:],u)
    def serve(s,root,name,u,*a):
        if s.command in ('PUT','DELETE'): return s.write(root,name)
        q=dict(parse_qsl(u.query))
        if q.get('comp')=='list' or q.get('list-type')=='2':
            pre=q.get('prefix',''); d=(ROOT if not W else T+'/written/')+root; al=sorted(x[len(d):] for x in glob.glob(d+'**',recursive=True) if os.path.isfile(x)); al=[x for x in al if x.startswith(pre)]
            m=q.get('marker') or q.get('continuation-token') or ''; al=[x for x in al if x>m]; more=len(al)>3; al=al[:3]; cnt('list')
            esc=lambda x:x.replace('&','&amp;')
            if 'comp' in q:
                assert q['restype']=='container'
                return s.out(200,('<?xml version="1.0"?><EnumerationResults><Blobs>'+''.join(f'<Blob><Name>{esc(x)}</Name></Blob>' for x in al)+'</Blobs>'+(f'<NextMarker>{al[-1]}</NextMarker>' if more else '<NextMarker />')+'</EnumerationResults>').encode())
            return s.out(200,('<ListBucketResult>'+(f'<IsTruncated>true</IsTruncated><NextContinuationToken>{al[-1]}</NextContinuationToken>' if more else '<IsTruncated>false</IsTruncated>')+''.join(f'<Contents><Key>{esc(x)}</Key></Contents>' for x in al)+'</ListBucketResult>').encode())
        assert name.startswith('lake/'),name
        fn=(ROOT if not W else T+'/written/')+root+name[5:]
        if not os.path.isfile(fn): return s.out(404,b'none')
        with L: N[0]+=1; n=N[0]
        cnt('read'); time.sleep(SLOW)
        if FAIL and n%FAIL==0: return s.out(503,b'busy')
        if HANG and n%HANG==0: cnt('hang'); time.sleep(6)
        sz=os.path.getsize(fn); etag='"'+hashlib.md5(fn.encode()).hexdigest()+'"'; g=s.headers.get('Range'); x,y=0,sz
        if s.headers.get('If-Match') not in (None,etag): return s.out(412)
        if s.headers.get('If-Match'): cnt('resume')
        if g: a,b=g[6:].split('-'); x,y=int(a),min(int(b)+1,sz)
        s.send_response(206 if g else 200); s.send_header('Content-Length',str(y-x)); s.send_header('ETag',etag); s.end_headers()
        if s.command=='HEAD': return
        with open(fn,'rb') as h: h.seek(x); b=h.read(y-x)
        if CUT and n%CUT==0 and len(b)>100000: cnt('cut'); s.wfile.write(b[:len(b)//2]); s.wfile.flush(); s.close_connection=True; s.connection.shutdown(2); return
        s.wfile.write(b)
    def cat(s,p,q):
        if p=='/cat/v1/config': return s.out(200,{'defaults':{},'overrides':{}})
        ps=p[len('/cat/v1/'):].split('/')
        if ps==['namespaces']: return s.out(200,{'namespaces':[['gs'],['az']]})
        k=ps[1]; mode=ps[3] if len(ps)>3 else ''
        if len(ps)==3: return s.out(200,{'identifiers':[{'namespace':[k],'name':'t'}]})
        loc={'gs':'gs://lake/wh/t x','az':'abfss://lake@devstoreaccount1.dfs.core.windows.net/wh/t x'}[k]
        mf=sorted(glob.glob(ROOT+k+'/lake/wh/t x/metadata/*.metadata.json'))[-1]
        md=json.load(open(mf)); base=f'http://127.0.0.1:{PORT}'
        if k=='gs':
            t=new('google','lake/wh/t x/'); c={'gcs.oauth2.token':t,'gcs.oauth2.token-expires-at':str(int(TOK[t][0]*1000)),'gcs.service.host':base+'/gs','gcs.oauth2.refresh-credentials-endpoint':'v1/namespaces/gs/tables/t/credentials'}
        else:
            t=new('sas','lake/wh/t x/'); se=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime(TOK[t][0])); sas=f'sv=2023-11-03&sr=d&se={quote(se,safe="")}&sp=rl&sig={quote(t)}'
            c={'adls.sas-token.devstoreaccount1.dfs.core.windows.net':sas,'adls.connection-string.devstoreaccount1.dfs.core.windows.net':base+'/az','adls.refresh-credentials-endpoint':'v1/namespaces/az/tables/t/credentials'}
            if 'NOSAID' not in E: c['adls.sas-token-expires-at-ms.devstoreaccount1.dfs.core.windows.net']=str(int(TOK[t][0]*1000))
        creds=[{'prefix':loc,'config':c}]
        if len(ps)==5: cnt('refresh'); return s.out(200,{'storage-credentials':creds})
        assert s.headers.get('X-Iceberg-Access-Delegation')=='vended-credentials'
        s.out(200,{'metadata-location':loc+'/metadata/'+os.path.basename(mf),'metadata':md,'config':{} if 'storage' in E.get('VEND','storage') else c,'storage-credentials':creds})
class S(ThreadingHTTPServer): request_queue_size=256; daemon_threads=True
S(('127.0.0.1',PORT),H).serve_forever()
