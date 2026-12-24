"""How many connections a cold query opens, and how much of it is spent waiting for handshakes, against a TLS store that treats connections
as S3 does (measured by s3_probe.py): no session tickets, 100 requests a connection, idle ones closed after 6 s.

usage: connections.py ICEBLOOD [RTT_MS [WORKERS..]]
A relay in front of the store delays the TCP handshake and each direction, so that every handshake flight costs its round trip. Bandwidth isn't
limited. Each query is also timed with handshakes that cost nothing, which bounds what connecting early or sharing connections can save.
N sets the rounds, 5 by default. Needs pyiceberg and openssl."""
import asyncio,os,re,shutil,ssl,statistics,subprocess,sys,tempfile,threading,time,urllib.parse
from xml.sax.saxutils import escape
BIN=os.path.abspath(sys.argv[1]); RTT=float(sys.argv[2])/1000 if len(sys.argv)>2 else .1; WORKERS=sys.argv[3:] or ['1','4']
ROOT=tempfile.mkdtemp(prefix='iceblood-conns-'); os.environ['ICEBLOOD_TESTS']=ROOT; os.environ.pop('HTTPS_PROXY',None)
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','nested'))
from fx import mk,pin,R,pa
import numpy as np
THINK=.02; MOST=100; IDLE=6; CONNS=[]; FREE=False; UP=set(); N=int(os.environ.get('N',5))
def cert():
    def o(*a): subprocess.run(['openssl',*a],check=True,capture_output=True,cwd=ROOT)
    o('req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256','-nodes','-days','2','-keyout','ca.key','-out','ca.pem','-subj','/CN=test CA')
    o('req','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256','-nodes','-keyout','s.key','-out','s.csr','-subj','/CN=localhost')
    open(f'{ROOT}/ext','w').write('subjectAltName=DNS:localhost,IP:127.0.0.1')
    o('x509','-req','-in','s.csr','-CA','ca.pem','-CAkey','ca.key','-CAcreateserial','-days','2','-out','s.pem','-extfile','ext')
def answer(path,rng):
    u=urllib.parse.urlparse(path); q=urllib.parse.parse_qs(u.query)
    if 'list-type' in q:
        d=u.path.strip('/'); p=q['prefix'][0]; out=''
        for n in sorted(os.listdir(f'{R}{d}/{p}')) if os.path.isdir(f'{R}{d}/{p}') else []:
            s=os.stat(f'{R}{d}/{p}{n}'); out+=f'<Contents><Key>{escape(p+n)}</Key><LastModified>2026-01-01T00:00:00.000Z</LastModified><ETag>"{s.st_mtime_ns}"</ETag><Size>{s.st_size}</Size></Contents>'
        return 200,f'<ListBucketResult>{out}</ListBucketResult>'.encode(),''
    f=R+urllib.parse.unquote(u.path).strip('/')
    if not os.path.isfile(f): return 404,b'',''
    b=open(f,'rb').read(); tag=f'ETag: "{os.stat(f).st_mtime_ns}"\r\n'
    if not rng: return 200,b,tag
    a,z=rng.split('-'); a,z=(max(len(b)-int(z),0),len(b)-1) if a=='' else (int(a),min(int(z or len(b)),len(b)-1))
    return 206,b[a:z+1],tag+f'Content-Range: bytes {a}-{z}/{len(b)}\r\n'
async def store(r,w):
    c={'up':time.monotonic(),'asks':[]}; CONNS.append(c); UP.add(w.get_extra_info('peername')[1])
    try:
        for k in range(MOST):
            h=(await asyncio.wait_for(r.readuntil(b'\r\n\r\n'),IDLE)).decode(); verb,path,_=h.split('\r\n')[0].split(' '); m=re.search(r'(?i)\r\nrange: bytes=(\S+)',h)
            c['asks'].append((time.monotonic(),path)); await asyncio.sleep(THINK+(RTT/2 if FREE and k==0 else 0)); code,b,more=answer(path,m and m[1])
            if k+1==MOST: more+='Connection: close\r\n'
            w.write(f'HTTP/1.1 {code} X\r\nContent-Length: {len(b)}\r\n{more}\r\n'.encode()+(b'' if verb=='HEAD' else b)); await w.drain()
    except (asyncio.IncompleteReadError,asyncio.TimeoutError,ConnectionError,ssl.SSLError): pass
    w.close()
async def relay(r,w):
    born=time.monotonic()
    try: r2,w2=await asyncio.open_connection('127.0.0.1',BACK,limit=1<<22)
    except OSError: return w.close()
    me=w2.get_extra_info('sockname')[1]
    async def pipe(a,b,ready):
        # Sleeping between reads would limit the bandwidth, so arrivals queue with the time they are due.
        q=asyncio.Queue()
        async def out():
            while True:
                due,x=await q.get(); d=due-time.monotonic()
                if d>0: await asyncio.sleep(d)
                if not x: break
                b.write(x); await b.drain()
            b.close()
        t=asyncio.ensure_future(out())
        try:
            while True:
                x=await a.read(1<<20); q.put_nowait(((time.monotonic() if FREE and me not in UP else max(time.monotonic(),ready)+RTT/2),x))
                if not x: break
            await t
        except ConnectionError: t.cancel(); b.close()
    # The kernel accepted at once: the client's SYN round trip delays its first bytes.
    await asyncio.gather(pipe(r,w2,0 if FREE else born+RTT),pipe(r2,w,0)); UP.discard(me)
def serve():
    async def go():
        global BACK,PORT
        x=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); x.load_cert_chain(f'{ROOT}/s.pem',f'{ROOT}/s.key'); x.minimum_version=ssl.TLSVersion.TLSv1_3; x.num_tickets=0
        s=await asyncio.start_server(store,'127.0.0.1',0,ssl=x,backlog=512); BACK=s.sockets[0].getsockname()[1]
        f=await asyncio.start_server(relay,'127.0.0.1',0,backlog=512,limit=1<<22); PORT=f.sockets[0].getsockname()[1]; ready.set()
        await asyncio.Event().wait()
    asyncio.run(go())
cert(); ready=threading.Event(); threading.Thread(target=serve,daemon=True).start(); ready.wait()
rng=np.random.default_rng(1)
def table(name,files,rows,cols):
    t=mk(name,pa.table({f'c{i}':pa.array([],pa.int64()) for i in range(cols)}))
    for _ in range(files): t.append(pa.table({f'c{i}':rng.integers(0,1<<40,rows) for i in range(cols)}))
    pin(t)
table('one',1,400000,6); table('eight',8,200000,6); table('many',300,2000,3)
ENV={'PATH':os.environ['PATH'],'HOME':ROOT,'AWS_ENDPOINT_URL':f'https://localhost:{PORT}','AWS_CA_BUNDLE':f'{ROOT}/ca.pem','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
print(f'RTT {RTT*1000:.0f} ms, store {THINK*1000:.0f} ms')
def run(q,n):
    CONNS.clear(); a=time.time(); r=subprocess.run([BIN,'--no-init','--folder','s3://wh','--workers',n,q],capture_output=True,text=True,env=ENV); took=time.time()-a
    if r.returncode: sys.exit(r.stderr)
    return took,r.stdout,[{**c,'asks':list(c['asks'])} for c in CONNS]
for q in 'select sum(c0),sum(c1),sum(c2) from one','select sum(c0),sum(c1),sum(c2),sum(c3) from eight where c4%7<>1','select sum(c0),sum(c1) from many':
    for n in WORKERS:
        cold=[]; free=[]
        for _ in range(N):
            FREE=False; cold.append(run(q,n)); FREE=True; free.append(run(q,n)[0])
        if len({x[1] for x in cold})>1: sys.exit('answers differ')
        cs=sorted(cold[-1][2],key=lambda c:c['up']); t0=cs[0]['up']; asks=sum(len(c['asks']) for c in cs)
        waves=[]
        for c in cs:
            if not waves or c['up']-waves[-1][0]>RTT/2: waves.append([c['up'],0])
            waves[-1][1]+=1
        a,b=statistics.median(x[0] for x in cold),statistics.median(free)
        print(f"{q.split(' from ')[1]:20} {n:>2} workers: {a:.2f} s, handshakes free {b:.2f} s ({(a-b)/RTT:.1f} RTT), {asks} requests, {len(cs)} connections, opened "+', '.join(f'{k} at {(t-t0)/RTT:.1f}' for t,k in waves[:6])+' RTT',flush=True)
shutil.rmtree(ROOT)
