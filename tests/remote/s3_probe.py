"""How S3 treats connections: handshake, session tickets, idle timeouts, requests a connection, other hosts on one connection, pipelining,
and the time a range takes by size and by the connections it is split over. Reads a few tens of MB of a public bucket without credentials, over at
most 17 connections at once, and takes about a minute. Goes through HTTPS_PROXY if set, which adds its own latency.

usage: s3_probe.py [REGION BUCKET KEY OTHER_BUCKET]
The buckets have to be in REGION and KEY has to be 9 MB or longer. OTHER_BUCKET is only asked for an object that may be missing."""
import os,re,socket,ssl,statistics,sys,threading,time,urllib.parse
REGION,BUCKET,KEY,OTHER=sys.argv[1:5] if len(sys.argv)>4 else ('us-east-1','noaa-ghcn-pds','ghcnd-stations.txt','noaa-gfs-bdp-pds')
END=f's3.{REGION}.amazonaws.com'; HOST=f'{BUCKET}.{END}'; MB=1<<20
PROXY=urllib.parse.urlparse(os.environ.get('HTTPS_PROXY') or os.environ.get('https_proxy') or '')
def dial(host,context=None,session=None):
    if PROXY.hostname:
        s=socket.create_connection((PROXY.hostname,PROXY.port),timeout=60); s.sendall(f'CONNECT {host}:443 HTTP/1.1\r\nHost: {host}:443\r\n\r\n'.encode()); b=b''
        while b'\r\n\r\n' not in b:
            x=s.recv(4096)
            if not x: raise OSError('the proxy closed the connection')
            b+=x
        if b.split()[1]!=b'200': raise OSError(b.split(b'\r\n')[0].decode())
    else: s=socket.create_connection((host,443),timeout=60)
    s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
    return (context or fresh()).wrap_socket(s,server_hostname=host,session=session)
def fresh():
    c=ssl.create_default_context(); c.set_alpn_protocols(['h2','http/1.1']); return c
def plain():
    c=ssl.create_default_context(); c.set_alpn_protocols(['http/1.1']); return c
def request(off,n,host=HOST,path=None): return f"GET {path or '/'+KEY} HTTP/1.1\r\nHost: {host}\r\nRange: bytes={off}-{off+n-1}\r\n\r\n".encode()
def answer(t):
    b=b''
    while b'\r\n\r\n' not in b:
        x=t.recv(65536)
        if not x: raise OSError('closed before an answer')
        b+=x
    head,body=b.split(b'\r\n\r\n',1); m=re.search(rb'(?i)\r\ncontent-length: (\d+)',head); n=int(m[1]) if m else 0; got=len(body)
    while got<n:
        x=t.recv(1<<18)
        if not x: raise OSError('cut off')
        got+=len(x)
    return head.split(b'\r\n')[0].decode()[9:],head.lower()
def ask(t,off,n,**k):
    a=time.monotonic(); t.sendall(request(off,n,**k)); s,h=answer(t); return (time.monotonic()-a)*1000,s,h
def warm(host=HOST):
    t=dial(host,plain()); ask(t,0,100); return t
def tickets():
    # OpenSSL shows a TLS 1.3 ticket only once the server's first data was read.
    alpn=[]; seen=0; reused=0; tls=set()
    for _ in range(12):
        c=fresh(); t=dial(HOST,c); alpn.append(t.selected_alpn_protocol()); tls.add(t.version()); ask(t,0,100); s=t.session; seen+=bool(s and s.has_ticket); t.close()
        if s and s.has_ticket: u=dial(HOST,c,s); reused+=u.session_reused; u.close()
    return f'{seen} of 12 connections got one, {reused} resumed, ALPN of h2 and http/1.1: {sorted(set(map(str,alpn)))}, {sorted(tls)}'
def idle(first):
    t=dial(END,plain())
    if first: ask(t,0,100)
    a=time.monotonic(); t.settimeout(45)
    try: t.recv(1); return f'closed by the server after {time.monotonic()-a:.1f} s'
    except TimeoutError: return 'open after 45 s'
def most():
    out=[]
    for _ in range(2):
        t=dial(HOST,plain())
        for k in range(1,301):
            if b'connection: close' in ask(t,k*10,100)[2]: break
        else: k='over 300'
        out.append(k)
    return f'the answer that says to close: {out}'
def hosts():
    t=dial(END,plain()); return [ask(t,0,100,host=h,path=p)[1] for h,p in ((END,f'/{BUCKET}/{KEY}'),(HOST,None),(f'{OTHER}.{END}','/index.html'),(HOST,None))]
def setup():
    rows=[]
    for _ in range(10):
        a=time.monotonic(); t=dial(HOST,plain()); b=(time.monotonic()-a)*1000; rows.append((b,ask(t,0,100)[0],ask(t,0,100)[0])); t.close()
    return 'dial and handshake %.0f ms, first request %.0f, second %.0f (medians of 10)'%tuple(statistics.median(x) for x in zip(*rows))
def pipelined():
    rows=[]
    for _ in range(5):
        t=warm(); a=time.monotonic()
        for i in range(8): ask(t,i*1000,100)
        b=time.monotonic(); t.sendall(b''.join(request(i*1000,100) for i in range(8))); got=b''
        while got.count(b'HTTP/1.1 206')<8 or len(got)<got.count(b'HTTP/1.1 206')*100:
            x=t.recv(65536)
            if not x: raise OSError('closed')
            got+=x
        rows.append(((b-a)*1000,(time.monotonic()-b)*1000)); t.close()
    return '8 requests of 100 bytes: %.0f ms one after another, %.0f ms sent together (medians of 5)'%tuple(statistics.median(x) for x in zip(*rows))
def ranges():
    t=warm(); return ', '.join(f"{n>>10} KiB {statistics.median(ask(t,i*1000,n)[0] for i in range(5)):.0f} ms" for n in (16384,65536,262144,MB,4*MB,8*MB))
def split():
    out=[]
    for k in 1,2,4,8:
        took=[]
        for _ in range(5):
            ts=[warm() for _ in range(k)]; n=8*MB//k; w=[threading.Thread(target=ask,args=(t,i*n,n)) for i,t in enumerate(ts)]; a=time.monotonic()
            for x in w: x.start()
            for x in w: x.join()
            took.append((time.monotonic()-a)*1000)
            for t in ts: t.close()
        out.append(f'{k}: {statistics.median(took):.0f} ms')
    return ', '.join(out)
def show(name,f,*a):
    try: x=f(*a)
    except Exception as e: x=f'FAILED {e!r}'
    print(f'{name}: {x}',flush=True)
slow=[threading.Thread(target=show,args=a) for a in (('idle after an answer',idle,True),('idle after the handshake',idle,False),('requests a connection',most),('session tickets',tickets),('one connection, path style, bucket, other bucket, bucket',hosts))]
for t in slow: t.start()
for t in slow: t.join()
# These are timed, so alone.
show('setup',setup); show('pipelining',pipelined); show('ranges on one connection',ranges); show('8 MiB split over open connections',split)
