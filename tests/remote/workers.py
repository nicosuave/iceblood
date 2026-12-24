# workers.py LAKE NAME=BIN.. : what a scan costs with different worker counts on a link that bounds it: time, CPU, context switches, requests,
# connections. Cold runs over HTTPS S3 on cores 0-2, in random order, medians. Env N rounds, W=1,4,16 worker counts, SQL the statement.
from place import TLS
import sys,os,json,time,subprocess,random,statistics,urllib.request as U
lake,*bs=sys.argv[1:]; N=int(os.environ.get('N','5')); W=[int(w) for w in os.environ.get('W','1,2,4,8,16').split(',')]
SQL=os.environ.get('SQL','select sum(l_extendedprice*l_discount) from lineitem where l_quantity<24')
op=U.build_opener(U.ProxyHandler({})); S='http://127.0.0.1:9110/_sim/'
def sim(p,post=False): return op.open(U.Request(S+p,data=b'' if post else None)).read()
ENV={'PATH':'/usr/bin','AWS_ENDPOINT_URL':'https://localhost:9443','AWS_CA_BUNDLE':TLS+'/ca.pem','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
def run(b,w):
    sim('reset',True); t=time.time()
    p=subprocess.Popen(['taskset','-c','0-2',b,'--no-init','--workers',str(w),'--folder','s3://'+lake,SQL],env=ENV,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    out=p.stdout.read(); err=p.stderr.read(); _,st,r=os.wait4(p.pid,0); d=time.time()-t; p.returncode=st
    if st: sys.exit(err.decode()[-500:])
    s=json.loads(sim('stats')); return out,(d*1e3,r.ru_utime*1e3,r.ru_stime*1e3,r.ru_nvcsw,r.ru_nivcsw,s['gets'],s['bytes']/1e6)
B=[x.split('=') for x in bs]; got={(k,w):[] for k,_ in B for w in W}; answers=set()
for _ in range(N):
    for (k,b),w in random.sample([(x,w) for x in B for w in W],len(B)*len(W)):
        a,v=run(b,w); answers.add(a); got[k,w].append(v)
if len(answers)>1: print('ANSWERS DIFFER',answers)
print(f"{'build':10}{'workers':>8}{'ms':>8}{'user ms':>9}{'sys ms':>8}{'switches':>10}{'forced':>8}{'requests':>10}{'MB':>8}")
for (k,w),v in got.items():
    m=[statistics.median(x[i] for x in v) for i in range(7)]
    print(f'{k:10}{w:8}{m[0]:8.0f}{m[1]:9.0f}{m[2]:8.0f}{m[3]:10.0f}{m[4]:8.0f}{m[5]:10.0f}{m[6]:8.1f}   range {min(x[0] for x in v):.0f}-{max(x[0] for x in v):.0f} ms')
