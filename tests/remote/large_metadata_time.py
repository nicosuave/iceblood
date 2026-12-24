"""large_metadata_time.py NAME=ICEBLOOD.. [duck]: cold queries of the table that large_metadata.py makes, over the store that up.sh starts, builds in
turns: time, CPU, requests, bytes, and how long opening the table and reading its manifests took. N is the number of rounds.
DuckDB attaches the same catalog, and the time of that counts, as iceblood's does."""
import glob,json,os,random,resource,statistics,subprocess,sys,tempfile,time,urllib.request as U
from place import EXT,TLS
S='http://127.0.0.1:9110/_sim/'; op=U.build_opener(U.ProxyHandler({})); N=int(os.environ.get('N','5')); HOST=os.environ.get('HOST_PORT','localhost:9443'); URI=os.environ.get('CATALOG','https://'+HOST+'/cat')
sim=lambda p,post=False: op.open(U.Request(S+p,data=b'' if post else None,method='POST' if post else 'GET')).read()
DAY='2025-11-07'
Q={'one day':f"select count(*) as n, sum(property_3_of_the_event) as s from big.d.events where ts >= timestamptz '{DAY} 00:00:00+00' and ts < timestamptz '{DAY} 00:00:00+00' + interval 1 day",
   'every manifest':"select count(*) as n from big.d.events where property_3_of_the_event = 5000"}
ENV={'PATH':'/usr/bin','AWS_ENDPOINT_URL':'https://'+HOST,'AWS_CA_BUNDLE':TLS+'/ca.pem','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1','HOME':tempfile.mkdtemp(),'TZ':'UTC'}
INIT=ENV['HOME']+'/init.sql'; open(INIT,'w').write(f"ATTACH '' AS big (TYPE iceberg, URI '{URI}', AUTHORIZATION_TYPE 'none');\n")
D=f"""
import duckdb,sys,time
c=duckdb.connect(); c.execute("set extension_directory='{EXT}'; load httpfs; load avro; load iceberg; set timezone='UTC'")
c.execute("set threads=12; set ca_cert_file='{TLS}/ca.pem'; create secret (type s3, key_id 'x', secret 'y', region 'us-east-1', endpoint '{HOST}', url_style 'path', use_ssl true)")
t=time.time(); c.execute("attach '' as big (type iceberg, endpoint '{URI}', authorization_type 'none')"); r=c.execute(sys.argv[1]).fetchall(); print(time.time()-t); print(*r[0])
"""
cpu=lambda: (lambda r: r.ru_utime+r.ru_stime)(resource.getrusage(resource.RUSAGE_CHILDREN))
def run(b,q):
    sim('reset',True); c=cpu(); t=time.time(); out=ENV['HOME']+'/profile'
    if b=='duck':
        r=subprocess.run(['taskset','-c','0-2',sys.executable,'-c',D,q],capture_output=True,text=True)
        if r.returncode: sys.exit(r.stderr[-800:])
        w,a=r.stdout.strip().split('\n')[-2:]; w=float(w); parts={}
    else:
        r=subprocess.run(['taskset','-c','0-2',b,'--init',INIT,'--profile-output',out,q],env=ENV,capture_output=True,text=True); w=time.time()-t
        if r.returncode: sys.exit(r.stderr[-800:])
        a=' '.join(r.stdout.split('\n')[1].split(',')); p=json.loads(open(out).read().split('\n')[0]); parts=p
    c=cpu()-c; s=json.loads(sim('stats')); return w*1e3,c*1e3,s['gets'],s['bytes']/1e6,a,parts
if __name__=='__main__':
    B=dict((x.split('=')+['duck'])[:2] for x in sys.argv[1:])
    for name,q in Q.items():
        got={k:[] for k in B}
        for _ in range(N):
            for k in random.sample(list(B),len(B)): got[k].append(run(B[k],q))
        if len({x[4] for v in got.values() for x in v})>1: print('ANSWERS DIFFER',{k:{x[4] for x in v} for k,v in got.items()})
        for k,v in got.items():
            m=lambda i: statistics.median(x[i] for x in v)
            print(f'{name:15} {k:8} {m(0):6.0f} ms (least {min(x[0] for x in v):.0f})  cpu {m(1):5.0f} ms  {m(2):4.0f} requests  {m(3):6.1f} MB',flush=True)
