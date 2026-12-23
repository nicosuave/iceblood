"""Strict stand-in for S3 (SigV4 checked, keys expire), STS, SSO, container credentials and EC2's metadata service.
awsim.py PORT ; LIFE = seconds that keys last, FAIL = every nth credential request gets 500, SLOWC = seconds that a credential answer takes.
Keys have names that tell how they were got: /who?k=KEY answers it, and awsim.PORT, beside the tables, holds counts."""
import sys,os; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from place import T
import sys,json,os,re,time,secrets,hashlib,hmac,threading,datetime
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import unquote,parse_qs,urlsplit,parse_qsl,quote
PORT=int(sys.argv[1]); E=os.environ; f=lambda k:float(E.get(k,0)); LIFE=f('LIFE') or 3600; FAIL=int(f('FAIL')); SLOWC=f('SLOWC')
L=threading.Lock(); CNT={}; N=[0]
KEYS={f'AKSTATIC{n}':(f'secret/{n}+x','',9e12,f'static{n}') for n in 'ABCDEFGH'}
IMDS={}; SSO={'live-token':9e12}; REFRESH={'refresh-1'}
def cnt(k):
    with L: CNT[k]=CNT.get(k,0)+1; open(f'{T}/awsim.{PORT}','w').write(json.dumps(CNT,sort_keys=True))
iso=lambda t:time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime(t))
def issue(name):
    k='ASIA'+secrets.token_hex(8).upper(); KEYS[k]=(secrets.token_urlsafe(24)+'/+=',secrets.token_urlsafe(40)+'==',time.time()+LIFE,name); cnt('issue '+name); return k
hm=lambda k,s:hmac.new(k,s.encode(),hashlib.sha256).digest()
class H(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(s,*a): pass
    def out(s,code,b=b'',hdr={}):
        if not isinstance(b,bytes): b=(b if isinstance(b,str) else json.dumps(b)).encode()
        if code>=400: cnt(f'e{code}'); print(code,s.command,s.path[:200],b[:300],flush=True)
        s.send_response(code); [s.send_header(k,v) for k,v in hdr.items()]; s.send_header('Content-Length',str(len(b))); s.end_headers()
        if s.command!='HEAD': s.wfile.write(b)
    def signer(s,service,region,body=b''):
        "the key that signed, or why not"
        a=s.headers.get('Authorization','')
        m=re.fullmatch(r'AWS4-HMAC-SHA256 Credential=([^/]+)/(\d{8})/([^/]+)/([^/]+)/aws4_request, SignedHeaders=([^,]+), Signature=(\w+)',a)
        if not m: return None,'MissingAuthenticationToken'
        k,day,rg,sv,names,sig=m.groups()
        if k not in KEYS: return None,'InvalidAccessKeyId'
        secret,token,end,name=KEYS[k]
        if s.headers.get('x-amz-security-token','')!=token: return None,'InvalidToken'
        if end<time.time(): return None,'ExpiredToken'
        if sv!=service or (region and rg!=region): return None,f'CredentialScope {sv} {rg}'
        u=urlsplit(s.path); path=u.path if service=='s3' else quote(u.path,safe='/~')
        q='&'.join(sorted(u.query.split('&'))) if u.query else ''
        h=s.headers.get('x-amz-content-sha256') or hashlib.sha256(body).hexdigest()
        if h!=hashlib.sha256(body).hexdigest() and h!='UNSIGNED-PAYLOAD': return None,'BadHash'
        ns=names.split(';'); assert 'host' in ns and ('x-amz-date' in ns) and (not token or 'x-amz-security-token' in ns)
        c='\n'.join([s.command,path,q]+[f'{n}:{s.headers[n].strip()}' for n in ns]+['',names,h]); d=s.headers['x-amz-date']
        assert abs(datetime.datetime.strptime(d+'+0000','%Y%m%dT%H%M%SZ%z').timestamp()-time.time())<300
        t='\n'.join(['AWS4-HMAC-SHA256',d,f'{day}/{rg}/{sv}/aws4_request',hashlib.sha256(c.encode()).hexdigest()])
        x=('AWS4'+secret).encode()
        for p in (day,rg,sv,'aws4_request'): x=hm(x,p)
        return (k,name) if hm(x,t).hex()==sig else (None,'SignatureDoesNotMatch')
    def flaky(s):
        time.sleep(SLOWC)
        with L: N[0]+=1; n=N[0]
        if FAIL and n%FAIL==0: s.out(500,b'oops'); return True
    def do_POST(s):
        b=s.rfile.read(int(s.headers.get('Content-Length',0))); p=urlsplit(s.path).path
        if p.startswith('/sts'):
            if s.flaky(): return
            q={k:v[0] for k,v in parse_qs(b.decode(),strict_parsing=True).items()}; err=lambda c,x,m='Not authorized':s.out(c,f'<ErrorResponse><Error><Type>Sender</Type><Code>{x}</Code><Message>{m}</Message></Error></ErrorResponse>')
            assert q['Version']=='2011-06-15' and re.fullmatch(r'[\w+=,.@-]{2,64}',q['RoleSessionName']); arn=q['RoleArn']; role=arn.split('/')[-1]
            if 'json' in s.headers.get('Accept',''): return s.out(200,{'AssumeRoleResponse':1})
            if q['Action']=='AssumeRoleWithWebIdentity':
                if q['WebIdentityToken']!='web.id+tok/en=': return err(400,'InvalidIdentityToken')
                name=f'web>{role}'
            else:
                k,name=s.signer('sts',E.get('STSREGION','eu-west-1'),b)
                if not k: return err(403,name)
                if role=='denied': return err(403,'AccessDenied',"User isn&apos;t authorized")
                if role=='ext' and q.get('ExternalId')!='ex&t=1': return err(403,'AccessDenied')
                if 'DurationSeconds' in q: name+=f'({q["DurationSeconds"]})'
                name=f'{name}>{role}'
            k=issue(name); x=KEYS[k]
            return s.out(200,f'<{q["Action"]}Response xmlns="https://sts.amazonaws.com/doc/2011-06-15/"><{q["Action"]}Result><AssumedRoleUser><AssumedRoleId>A:b</AssumedRoleId><Arn>arn:aws:sts::123456789012:assumed-role/{role}/x</Arn></AssumedRoleUser><Credentials><AccessKeyId>{k}</AccessKeyId><SecretAccessKey>{x[0]}</SecretAccessKey><SessionToken>{x[1]}</SessionToken><Expiration>{iso(x[2])}</Expiration></Credentials></{q["Action"]}Result></{q["Action"]}Response>',{'Content-Type':'text/xml'})
        if p=='/oidc/token':
            if s.flaky(): return
            j=json.loads(b); r=j.get('refreshToken')
            if j.get('grantType')!='refresh_token' or j.get('clientId')!='cid' or j.get('clientSecret')!='cs"x' or r not in REFRESH: cnt('BADREFRESH'); return s.out(400,{'error':'invalid_grant','error_description':'used'})
            REFRESH.discard(r); n=f'refresh-{secrets.token_hex(3)}'; REFRESH.add(n); t='sso-'+secrets.token_hex(4); SSO[t]=time.time()+LIFE; cnt('sso-refresh')
            return s.out(200,{'accessToken':t,'expiresIn':int(LIFE),'refreshToken':n,'tokenType':'Bearer'})
        s.out(404)
    def do_DELETE(s): s.store(b'')
    def store(s,b):
        k,name=s.signer('s3',E.get('S3REGION'),b); cnt(f's3 {s.command} {name}')
        if not k: return s.out(400 if name=='ExpiredToken' else 403,f'<Error><Code>{name}</Code></Error>')
        fn=T+'/store'+unquote(urlsplit(s.path).path)[3:]
        with L:
            if s.command=='DELETE': os.path.exists(fn) and os.remove(fn); return s.out(204)
            if s.headers.get('If-None-Match')=='*' and os.path.exists(fn): return s.out(412,'<Error><Code>PreconditionFailed</Code></Error>')
            os.makedirs(os.path.dirname(fn),exist_ok=True); open(fn,'wb').write(b)
        s.out(200)
    def do_PUT(s):
        if s.path.startswith('/s3/'): return s.store(s.rfile.read(int(s.headers['Content-Length'])))
        if s.path=='/imds/latest/api/token':
            if s.flaky(): return
            if s.headers.get('X-aws-ec2-metadata-token-ttl-seconds')!='21600': return s.out(400)
            t=secrets.token_hex(8); IMDS[t]=1; return s.out(200,t,{'X-aws-ec2-metadata-token-ttl-seconds':'21600'})
        s.out(404)
    def do_GET(s):
        u=urlsplit(s.path); p=unquote(u.path); q=dict(parse_qsl(u.query))
        if p=='/who': return s.out(200,KEYS.get(q['k'],('','','','?'))[3])
        if p.startswith('/imds/'):
            if s.flaky(): return
            if s.headers.get('x-aws-ec2-metadata-token') not in IMDS: return s.out(401)
            p=p[5:]
            if p=='/latest/meta-data/placement/region': cnt('imds-region'); return s.out(200,b'eu-west-1')
            if 'NOROLE' in E: return s.out(404)
            if p=='/latest/meta-data/iam/security-credentials/': return s.out(200,b'machine-role')
            if p=='/latest/meta-data/iam/security-credentials/machine-role':
                k=issue('machine'); x=KEYS[k]; return s.out(200,{'Code':'Success','LastUpdated':iso(time.time()),'Type':'AWS-HMAC','AccessKeyId':k,'SecretAccessKey':x[0],'Token':x[1],'Expiration':iso(x[2])})
            return s.out(404)
        if p=='/box':
            if s.flaky(): return
            if s.headers.get('Authorization')!='box-token': return s.out(403,{'code':'AccessDenied','message':'bad token'})
            k=issue('container'); x=KEYS[k]; return s.out(200,{'AccessKeyId':k,'SecretAccessKey':x[0],'Token':x[1],'Expiration':iso(x[2]),'RoleArn':'x'})
        if p=='/sso/federation/credentials':
            if s.flaky(): return
            if SSO.get(s.headers.get('x-amz-sso_bearer_token'),0)<time.time(): return s.out(401,{'message':'Session token not found or invalid','__type':'UnauthorizedException'})
            k=issue(f'sso {q["account_id"]} {q["role_name"]}'); x=KEYS[k]; return s.out(200,{'roleCredentials':{'accessKeyId':k,'secretAccessKey':x[0],'sessionToken':x[1],'expiration':int(x[2]*1000)}})
        if p.startswith('/proc'): k=issue('process'); x=KEYS[k]; return s.out(200,{'Version':1,'AccessKeyId':k,'SecretAccessKey':x[0],'SessionToken':x[1],'Expiration':iso(x[2])})
        if p.startswith('/glue/'):
            k,name=s.signer('glue',E.get('GLUEREGION','eu-west-1')); cnt('glue '+name)
            if not k: return s.out(E.get('GLUECODE') and int(E['GLUECODE']) or 403,{'error':{'message':name,'type':name,'code':403}})
            if p=='/glue/v1/config': return s.out(200,{'defaults':{'prefix':'catalogs/123'},'overrides':{}})
            if p=='/glue/v1/catalogs/123/namespaces/n/tables/t x':
                import glob; m=max(glob.glob(T+'/lake/gs/lake/s3/t x/metadata/*.metadata.json')); return s.out(200,{'metadata-location':'s3://lake/s3/t x/metadata/'+m.split('/')[-1],'metadata':json.load(open(m)),'config':{}})
            return s.out(404,{'error':{'message':'none','type':'NoSuchTableException','code':404}})
        if p.startswith('/s3/'):
            k,name=s.signer('s3',E.get('S3REGION'))
            cnt('s3 '+name)
            if not k: return s.out(400 if name=='ExpiredToken' else 403,f'<Error><Code>{name}</Code></Error>')
            fn=T+'/lake/gs'+p[3:]
            if p.startswith('/s3/new/'): fn=T+'/store'+p[3:]
            if q.get('list-type'):
                pre=q.get('prefix',''); root=T+'/store'+p[3:].rstrip('/')+'/'; ks=[os.path.join(d,x)[len(root):] for d,_,xs in os.walk(root) for x in xs]; return s.out(200,'<ListBucketResult><IsTruncated>false</IsTruncated>'+''.join(f'<Contents><Key>{k}</Key></Contents>' for k in ks if k.startswith(pre))+'</ListBucketResult>')
            if not os.path.isfile(fn): return s.out(404,b'none')
            time.sleep(f('SLOW')); sz=os.path.getsize(fn); g=s.headers.get('Range'); x,y=0,sz
            if g: a,b=g[6:].split('-'); x,y=int(a),min(int(b)+1,sz)
            s.send_response(206 if g else 200); s.send_header('Content-Length',str(y-x)); s.end_headers()
            if s.command!='HEAD':
                with open(fn,'rb') as h: h.seek(x); s.wfile.write(h.read(y-x))
            return
        s.out(404)
    do_HEAD=do_GET
class S(ThreadingHTTPServer): request_queue_size=256; daemon_threads=True
S(('127.0.0.1',PORT),H).serve_forever()
