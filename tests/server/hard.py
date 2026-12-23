import sys, os; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from check import *
import socket, ssl, subprocess, os
def raw(b,wait=.5):
    s=socket.create_connection(HOST); s.sendall(b); s.settimeout(wait); o=b''
    try:
        while True:
            x=s.recv(1<<20)
            if not x: return o,'closed'
            o+=x
    except TimeoutError: return o,'open'
o,st=raw(b'POST /v1/query HTTP/1.0\r\nContent-Length: 8\r\n\r\nselect 1'); print('1.0',o.split(b'\r\n\r\n')[0][:300],st,pa.ipc.open_stream(o.split(b'\r\n\r\n',1)[1]).read_all().to_pylist())
o,st=raw(b'POST /v1/query HTTP/1.1\r\nContent-Length: 8\r\n\r\nselect 1'*3); print('pipelined',o.count(b'HTTP/1.1 200'),st); assert o.count(b'HTTP/1.1 200')==3
o,st=raw(b'POST /v1/query HTTP/1.1\r\nExpect: 100-continue\r\nContent-Length: 8\r\n\r\n'); print('expect',o,st)
for b in (b'GARBAGE\r\n\r\n',b'POST /v1/query HTTP/1.1\r\n\r\n',b'GET /v1/query HTTP/1.1\r\n\r\n',b'GET / HTTP/1.1\r\n\r\n',b'POST /v1/query HTTP/1.1\r\nContent-Length: 99999999\r\n\r\n',b'POST /v1/query HTTP/1.1\r\nIceblood-Query-Id: a b\r\nContent-Length: 1\r\n\r\nx',b'GET /v1/tables?namespace=..%1F.. HTTP/1.1\r\n\r\n',b'GET /v1/%zz HTTP/1.1\r\n\r\n',b'X'*70000,b'GET /v1/query/zzz/1 HTTP/1.1\r\nConnection: close\r\n\r\n'):
    o,st=raw(b,.2); print(b[:40],'->',o[:40].split(b'\r\n')[0],o.split(b'\r\n\r\n')[-1][:90],st)
# cancel while running
def meth(m,p):
    c=http.client.HTTPConnection(*HOST); c.request(m,p); r=c.getresponse(); b=r.read(); return r.status,b
big='select a.k, count(*) from s.lineitem a join s.lineitem b on a.k=b.k where a.comment like \'%9%1%\' group by 1 order by 2,1'
t=time.time(); r=q(big,8); print('full run',time.time()-t,r[0])
res={}
def go(): t=time.time(); res['r']=q(big,8,**{'Iceblood-Query-Id':'c1'}); res['t']=time.time()-t
th=threading.Thread(target=go); th.start(); time.sleep(.1); print(meth('GET','/v1/query/c1'),meth('DELETE','/v1/query/c1')); th.join(); assert res['r'][0]==499; print('cancelled',res['r'][:2],res['t'],meth('GET','/v1/query/c1'))
print(meth('DELETE','/v1/query/never'), 'after', table(q('select count(*) from s.kinds')[1]).to_pylist())
# cancel mid-stream, and duplicate/foreign stream reads
c=http.client.HTTPConnection(*HOST); c.request('POST','/v1/query',b'select * from s.lineitem',{'Iceblood-Query-Id':'c2','Iceblood-Max-Streams':'4'}); r=c.getresponse(); r.read(1000); print(dict(r.getheaders()))
print(meth('DELETE','/v1/query/c2'))
try: r.read(); raise SystemExit('a cancelled result was read whole')
except http.client.IncompleteRead as e: print('incomplete, good')
print(meth('GET','/v1/query/c2/1'))
n,bs,i=q('select * from s.kinds',4); print(meth('GET',f'/v1/query/{i}/1'),meth('GET',f'/v1/query/{i}'),meth('GET',f'/v1/query/{i}/77'))
# client goes away
c=http.client.HTTPConnection(*HOST); c.request('POST','/v1/query',b'select * from s.lineitem',{'Iceblood-Query-Id':'c3'}); r=c.getresponse(); r.read(10); r.close(); c.close(); time.sleep(.5); print(meth('GET','/v1/query/c3'))
# many clients
def one(i): return table(q('select count(*) c, sum(k) s from s.lineitem where k>=%d'%i,2)[1]).to_pylist()[0]['c']
t=time.time()
with ThreadPoolExecutor(48) as p: assert list(p.map(one,range(96)))==[6_000_000-i for i in range(96)]
print('96 queries, 48 at once',time.time()-t)
# TLS and tokens
ctx=ssl.create_default_context(cafile=os.environ['ICEBLOOD_TEST_CERT'])
def tq(tok,sql=b'select * from s.kinds order by id'):
    c=http.client.HTTPSConnection('localhost',8443,context=ctx); out=[]
    for _ in range(2):
        c.request('POST','/v1/query',sql,{'Authorization':'Bearer '+tok,'Accept':'application/vnd.apache.arrow.stream; codecs=lz4'}); r=c.getresponse(); out.append((r.status,r.read()))
    return out
a=tq('sesame'); assert all(s==200 for s,_ in a); print('tls',[(s,len(b),pa.ipc.open_stream(b).read_all().num_rows) for s,b in a])
assert all(s==401 for s,_ in tq('wrong'))
r=subprocess.run([os.environ['ICEBLOOD'],'serve','--listen','0.0.0.0:9'],env={**os.environ,'ICEBLOOD_TOKEN':''},capture_output=True,text=True,timeout=10); assert r.returncode!=0 and 'ICEBLOOD_TOKEN' in r.stderr
