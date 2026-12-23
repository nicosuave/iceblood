# remote.py QDIR LAKE NAME=BIN... [duck] : cold runs over HTTPS S3; env N rounds, Q=q01,q02
from place import DATA,EXT,TLS
import sys,os,glob,json,time,subprocess,urllib.request as U,re,random,resource
qd,lake,*bs=sys.argv[1:]; N=int(os.environ.get('N','2')); only=os.environ.get('Q'); S='http://127.0.0.1:9110/_sim/'
op=U.build_opener(U.ProxyHandler({}))
def sim(p,post=False): return op.open(U.Request(S+p,data=b'' if post else None,method='POST' if post else 'GET')).read()
D='''
import duckdb,sys,re,time,glob,os
c=duckdb.connect(config={'allow_unsigned_extensions':'false'}); c.execute("set extension_directory='@EXT'; load httpfs")
c.execute("set threads=12; set ca_cert_file='@TLS/ca.pem'; set s3_endpoint='localhost:9443'; set s3_use_ssl=true; set s3_url_style='path'; set s3_access_key_id='x'; set s3_secret_access_key='y'; set s3_region='us-east-1'")
q=open(sys.argv[1]).read(); lake=sys.argv[2]; R='@DATA'
t=time.time()
for n in os.listdir(R+lake):
    if re.search(r'\\b'+n+r'\\b',q): c.execute(f"create view {n} as from read_parquet({['s3://'+f[len(R):] for f in glob.glob(R+lake+'/'+n+'/data/**/*.parquet',recursive=True)]!r})")
t1=time.time(); c.execute(q).fetchall(); t2=time.time(); print(t1-t, t2-t1)
'''.replace('@EXT',EXT).replace('@TLS',TLS).replace('@DATA',DATA)
ANS={}; OPEN=[0,0]  # DuckDB's time to create its views, kept out of its query times

def cpu(): r=resource.getrusage(resource.RUSAGE_CHILDREN); return r.ru_utime+r.ru_stime
def run(b,f,k=''):
    sim('reset',True); c=cpu(); t=time.time()
    if b=='duck':
        r=subprocess.run(['taskset','-c','0-2',sys.executable,'-c',D,f,lake],capture_output=True,text=True)
        if r.returncode: print(r.stderr[-300:]); return None
        o,w=map(float,r.stdout.split()[-2:]); OPEN[0]+=o; OPEN[1]+=1
    else:
        r=subprocess.run(['taskset','-c','0-2',b,'--warehouse','s3://'+lake,'--file',f],env={**({'GLIBC_TUNABLES':os.environ['T_'+k]} if 'T_'+k in os.environ else {}),'PATH':'/usr/bin','AWS_ENDPOINT_URL':'https://localhost:9443','AWS_CA_BUNDLE':TLS+'/ca.pem','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'},capture_output=True,text=True); w=time.time()-t
        if r.returncode: print(f,r.stderr[-300:]); return None
        a='\n'.join(l for l in r.stdout.split('\n') if not l.startswith('time_us'))
        if ANS.setdefault(f,a)!=a: print('ANSWERS DIFFER',f)
    c=cpu()-c; s=json.loads(sim('stats')); return w*1e3,c*1e3,s['gets'],s['bytes']/1e6
B=[(x.split('=')+['duck'])[:2] if '=' in x else (x,'duck') for x in bs]; T={}
for f in sorted(glob.glob(qd+'/*.sql')):
    n=os.path.basename(f)[:-4]
    if only and n not in only.split(','): continue
    got={k:[] for k,_ in B}
    for _ in range(N):
        for k,b in random.sample(B,len(B)):
            r=run(b,f,k)
            if r: got[k].append(r)
    print(n,'  '.join(f'{k} '+(lambda m:f'{m[0]:6.0f} ms cpu {m[1]:6.0f} req {m[2]:4} {m[3]:6.1f} MB')(min(v)) for k,v in got.items() if v),flush=True)
    for k,v in got.items():
        if v: T.setdefault(k,[]).append(min(v))
for k,v in T.items(): print('TOTAL',k,*(f'{sum(x[i] for x in v):.0f}' for i in range(4)))

if OPEN[1]: print(f'DuckDB setup, per query: {OPEN[0]/OPEN[1]*1e3:.0f} ms')
