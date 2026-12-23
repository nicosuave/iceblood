"""Runs iceblood and boto3 with the same settings against awsim.py, and compares whose keys each used.
cases.py IB [name] ; LIFE, FAIL, SLOWC, SLOW go to the server."""
import sys,os; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from place import T,HERE
import sys,os,subprocess,json,time,random,shutil,hashlib,concurrent.futures as cf,urllib.request
IB=sys.argv[1]; ONLY=sys.argv[2:]; PY=sys.executable; W=T+'/aws'; os.makedirs(W,exist_ok=True)
RIGHT='3000000,4499998500000,1498334335,item number 100000049 ,item number 999999853'
A=lambda n:f'aws_access_key_id = AKSTATIC{n}\naws_secret_access_key = secret/{n}+x\n'
EA=lambda n:{'AWS_ACCESS_KEY_ID':f'AKSTATIC{n}','AWS_SECRET_ACCESS_KEY':f'secret/{n}+x'}
R='arn:aws:iam::123456789012:role/'
B='http://127.0.0.1:@P'; IM={'AWS_EC2_METADATA_SERVICE_ENDPOINT':B+'/imds'}; BOX={'AWS_CONTAINER_CREDENTIALS_FULL_URI':B+'/box','AWS_CONTAINER_AUTHORIZATION_TOKEN':'box-token'}
WEB={'AWS_WEB_IDENTITY_TOKEN_FILE':'@H/web','AWS_ROLE_ARN':R+'eks'}
S='sso_account_id = 123456789012\nsso_role_name = Admin\n'; SU='sso_start_url = https://d-1.awsapps.com/start\nsso_region = eu-west-1\n'
PROC=f'credential_process = curl -s {B}/proc\n'
# name: (env, config, credentials, expected identity or the error's text, sso cache)
C={
'env':(EA('A'),'',f'[default]\n{A("B")}','staticA'),
'env over profile':(EA('A')|{'AWS_PROFILE':'x'},f'[profile x]\n{A("B")}','','staticA'),
'credentials':({},'',f'[default]\n{A("B")}','staticB'),
'config':({},f'[default]\n{A("C")}','','staticC'),
'both files':({},f'[default]\n{A("C")}',f'[default]\n{A("B")}','staticB'),
'profile':({'AWS_PROFILE':'x y'},f'[profile "x y"]\nregion=eu-west-1\n{A("C")}',f'[default]\n{A("B")}','staticC'),
'role':({'AWS_PROFILE':'r'},f'[profile r]\nrole_arn = {R}one\nsource_profile = base\nduration_seconds = 900\nregion=eu-west-1\n',f'[base]\n{A("D")}','staticD(900)>one'),
'role chain':({'AWS_PROFILE':'r'},f'[profile r]\nrole_arn = {R}two\nsource_profile = m\nexternal_id = qq\nregion=eu-west-1\n[profile m]\nrole_arn={R}ext\nexternal_id=ex&t=1\nsource_profile=base\nrole_session_name=me@x\n',f'[base]\n{A("D")}','staticD>ext>two'),
'role self':({},f'[default]\nrole_arn = {R}one\nsource_profile = default\nregion=eu-west-1\n',f'[default]\n{A("D")}','staticD>one'),
'role env':(EA('E')|{'AWS_PROFILE':'r'},f'[profile r]\nrole_arn={R}one\ncredential_source=Environment\n','','staticE'),
'role ec2':(IM|{'AWS_PROFILE':'r'},f'[profile r]\nrole_arn={R}one\ncredential_source=Ec2InstanceMetadata\nregion=eu-west-1\n','','machine>one'),
'role ecs':(BOX|{'AWS_PROFILE':'r'},f'[profile r]\nrole_arn={R}one\ncredential_source=EcsContainer\nregion=eu-west-1\n','','container>one'),
'role on process':({'AWS_PROFILE':'r'},f'[profile r]\nrole_arn={R}one\nsource_profile=p\nregion=eu-west-1\n[profile p]\n{PROC}','','process>one'),
'role on sso':({'AWS_PROFILE':'r'},f'[profile r]\nrole_arn={R}one\nsource_profile=p\nregion=eu-west-1\n[profile p]\n{S}sso_session=s\n[sso-session s]\n{SU}','','sso 123456789012 Admin>one','fresh'),
'web env':(WEB,'','','web>eks'),
'web env over keys':(WEB,'',f'[default]\n{A("B")}','web>eks'),
'web profile':({},f'[default]\nrole_arn={R}w\nweb_identity_token_file=@H/web\nregion=eu-west-1\n','','web>w'),
'role on web':({'AWS_PROFILE':'r'},f'[profile r]\nrole_arn={R}one\nsource_profile=w\nregion=eu-west-1\n[profile w]\nrole_arn={R}w\nweb_identity_token_file=@H/web\n','','web>w>one'),
'sso':({},f'[default]\n{S}sso_session=s\n[sso-session s]\n{SU}','','sso 123456789012 Admin','fresh'),
'sso refresh':({},f'[default]\n{S}sso_session=s\n[sso-session s]\n{SU}','','sso 123456789012 Admin','old'),
'sso legacy':({},f'[default]\n{S}{SU}','','sso 123456789012 Admin','fresh legacy'),
'process':({},f'[default]\n{PROC}','','process'),
'process and keys':({},f'[default]\n{PROC}',f'[default]\n{A("B")}','staticB'),
'process and config keys':({},f'[default]\n{PROC}{A("B")}','','process'),
'container':(BOX,'','','container'),
'container file':({'AWS_CONTAINER_CREDENTIALS_FULL_URI':B+'/box','AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE':'@H/box'},'','','container'),
'container after profile':(BOX,'',f'[default]\n{A("B")}','staticB'),
'ec2':(IM,'','','machine'),
'ec2 after container':(IM|BOX,'','','container'),
# errors
'x no profile':({'AWS_PROFILE':'nix'},'','','!profile "nix"'),
'x denied':({'AWS_PROFILE':'r'},f'[profile r]\nrole_arn={R}denied\nsource_profile=b\nregion=eu-west-1\n',f'[b]\n{A("A")}',"!AccessDenied User isn't authorized"),
'x half':({'AWS_ACCESS_KEY_ID':'AKSTATICA'},'',f'[default]\n{A("B")}','!AWS_SECRET_ACCESS_KEY'),
'x sso gone':({},f'[default]\n{S}sso_session=s\n[sso-session s]\n{SU}','','!Run aws sso login'),
'x sso old':({},f'[default]\n{S}{SU}','','!Run aws sso login','old legacy'),
'x box':(BOX|{'AWS_CONTAINER_AUTHORIZATION_TOKEN':'no'},'','','!bad token'),
'x process':({},'[default]\ncredential_process=sh -c "echo nope >&2; exit 4"\n','','!nope'),
'x loop':({'AWS_PROFILE':'a'},f'[profile a]\nrole_arn={R}a\nsource_profile=b\n[profile b]\nrole_arn={R}b\nsource_profile=a\n','','!based on each other'),
'x nothing':({'AWS_EC2_METADATA_DISABLED':'true'},'[default]\nregion=x\n','','!no AWS credentials were found'),
}
def serve(port,env={}):
    p=subprocess.Popen([PY,HERE+'/aws/awsim.py',str(port)],env=os.environ|env,stdout=open(f'{T}/awsim.{port}.log','w'),stderr=subprocess.STDOUT)
    for _ in range(100):
        try: urllib.request.urlopen(f'http://127.0.0.1:{port}/who?k=x'); break
        except Exception: time.sleep(.05)
    return p
def home(h,port,config,cred,cache=''):
    shutil.rmtree(h,ignore_errors=True); os.makedirs(h+'/.aws/sso/cache'); s=lambda t:t.replace('@P',str(port)).replace('@H',h)
    if config: open(h+'/.aws/config','w').write(s(config))
    if cred: open(h+'/.aws/credentials','w').write(s(cred))
    open(h+'/web','w').write('web.id+tok/en='); open(h+'/box','w').write('box-token')
    if cache:
        name='https://d-1.awsapps.com/start' if 'legacy' in cache else 's'; t=time.time()+(36000 if 'fresh' in cache else -60); iso=lambda t:time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime(t))
        json.dump({'startUrl':'https://d-1.awsapps.com/start','region':'eu-west-1','accessToken':'live-token' if 'fresh' in cache else 'gone','expiresAt':iso(t),'clientId':'cid','clientSecret':'cs"x','registrationExpiresAt':iso(time.time()+9e5),'refreshToken':'refresh-1'},open(f'{h}/.aws/sso/cache/{hashlib.sha1(name.encode()).hexdigest()}.json','w'))
def envof(h,port,env):
    b=f'http://127.0.0.1:{port}'
    e={'PATH':os.environ['PATH'],'HOME':h,'NO_PROXY':'127.0.0.1','AWS_ENDPOINT_URL_S3':b+'/s3','AWS_ENDPOINT_URL_STS':b+'/sts','AWS_ENDPOINT_URL_SSO':b+'/sso','AWS_ENDPOINT_URL_SSO_OIDC':b+'/oidc'}
    e|={k:v.replace('@P',str(port)).replace('@H',h) for k,v in env.items()}
    if not any(x in e for x in ('AWS_REGION',)) and 'ec2' not in h: e['AWS_REGION']='eu-west-1'
    return e
BOTO='''
import boto3,botocore,urllib.request,sys,logging
try:
    s=boto3.Session(region_name="eu-west-1"); c=s.get_credentials()
    if c is None: print("!none")
    else: print(urllib.request.urlopen(sys.argv[1]+c.get_frozen_credentials().access_key).read().decode())
except Exception as e: print("!"+type(e).__name__+" "+str(e)[:150].replace("\\n"," "))
'''
def boto(e,port): return subprocess.run([PY,'-I','-c',BOTO,f'http://127.0.0.1:{port}/who?k='],env=e,capture_output=True,text=True).stdout.strip()
def ib(e,q='select count(*),sum(id),sum(k),min(s),max(s) from "t x"',lim=60):
    r=subprocess.run([IB,'--warehouse','s3://lake/s3','--file',HERE+'/q1.sql'],env=e,capture_output=True,text=True,timeout=lim); return r.stdout+r.stderr
def glue(i,name):
    base=name[5:]; x=C[base]; port=21000+i; h=f'{W}/homes/{name.replace(" ","_")}'; srv=serve(port,{k:os.environ[k] for k in ('LIFE','FAIL','SLOWC','SLOW','GLUECODE') if k in os.environ})
    try:
        home(h,port,x[1],x[2],x[4] if len(x)>4 else ''); e=envof(h,port,x[0])|{'ICEBERG_CATALOG_URI':f'http://127.0.0.1:{port}/glue','ICEBERG_CATALOG_AWS_SERVICE':'glue'}
        t=time.time(); r=subprocess.run([IB,'--repeat',os.environ.get('REP','1'),'select count(*),sum(id),sum(k),min(s),max(s) from n."t x"'],env=e,capture_output=True,text=True,timeout=90); o=r.stdout+r.stderr
        n=json.load(open(f'{T}/awsim.{port}')) if os.path.exists(f'{T}/awsim.{port}') else {}
        ok=(RIGHT in o and f'glue {x[3]}' in n and f's3 {x[3]}' in n) if x[3][0]!='!' else x[3][1:] in o
        return f'{"ok  " if ok else "FAIL"} {name:24} {time.time()-t:5.1f}s {json.dumps(n)[:300]}'+('' if ok and x[3][0]!='!' else '\n      '+o[:500])
    finally: srv.kill(); srv.wait()
def one(i,name):
    if name.startswith('glue '): return glue(i,name)
    x=C[name]; port=21000+i; h=f'{W}/homes/{name.replace(" ","_")}'; srv=serve(port,{k:os.environ[k] for k in ('LIFE','FAIL','SLOWC','SLOW') if k in os.environ})
    try:
        cache=x[4] if len(x)>4 else ''; b=''
        if 'NOBOTO' not in os.environ: home(h,port,x[1],x[2],cache); b=boto(envof(h,port,x[0]),port); srv.kill(); srv.wait(); srv=serve(port,{k:os.environ[k] for k in ('LIFE','FAIL','SLOWC','SLOW') if k in os.environ})
        home(h,port,x[1],x[2],cache); t=time.time()
        o=ib(envof(h,port,x[0])); t=time.time()-t; n=json.load(open(f'{T}/awsim.{port}')) if os.path.exists(f'{T}/awsim.{port}') else {}
        who={k[3:] for k in n if k.startswith('s3 ')}
        if x[3][0]=='!': ok=x[3][1:] in o and RIGHT not in o and (not b or b[0]=='!')
        else: ok=RIGHT in o and x[3] in who and (not b or b==x[3])
        return f'{"ok  " if ok else "FAIL"} {name:24} {t:5.1f}s boto3: {b[:90]!r} counts: {json.dumps({k:v for k,v in n.items()})[:260]}'+('' if ok and x[3][0]!='!' else '\n       '+o.strip()[:500])
    finally: srv.kill(); srv.wait()
if __name__=='__main__':
    for f in os.listdir(T):
        if f.startswith('awsim.'): os.remove(T+'/'+f)
    names=ONLY or list(C); bad=0
    with cf.ThreadPoolExecutor(4) as ex:
        for r in ex.map(lambda a:one(*a),enumerate(names)): print(r,flush=True); bad+=r.startswith('FAIL')
    sys.exit(bool(bad))
