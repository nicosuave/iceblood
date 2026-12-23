import http.client,threading,time,subprocess,pyarrow as pa,os,signal,json
H=('127.0.0.1',8123)
def m(me,p,b=None,**h):
    c=http.client.HTTPConnection(*H,timeout=60); c.request(me,p,b,h); r=c.getresponse(); return r.status,r.read(),r
def eng(): return subprocess.run(['pgrep','-f','--',f"^{os.environ['ICEBLOOD']} serve --as-engine"],capture_output=True,text=True).stdout.split()
def count(b): return pa.ipc.open_stream(b).read_all().num_rows
print('engines',eng())
if m('POST','/v1/query',b'select crash_now')[0]!=500: print('not a crash build (see README.md): only killing engines')
else:
    # good queries, and slow big readers, beside constant crashes
    stop=False; ok=[0]; bad=[]; crashes=[0]
    def good():
        while not stop:
            s,b,_=m('POST','/v1/query',b'select mode, count(*) from s.lineitem group by 1')
            if s==200: assert count(b)>0; ok[0]+=1
            else: bad.append((s,b))
    def crasher():
        while not stop:
            s,b,_=m('POST','/v1/query',b'select crash_now'); assert s==500 and b'crashed' in b,(s,b); crashes[0]+=1
    big=[]
    def reader():
        c=http.client.HTTPConnection(*H,timeout=60); c.request('POST','/v1/query',b'select k,q,price from s.lineitem'); r=c.getresponse(); d=[]
        try:
            while (x:=r.read(1<<22)): d.append(x); time.sleep(.03)
            big.append(count(b''.join(d)))
        except Exception as e: big.append(repr(e)[:80])
    ts=[threading.Thread(target=f) for f in (good,crasher,reader,reader)]
    [t.start() for t in ts]; time.sleep(9); stop=True; [t.join() for t in ts]
    print('ok',ok,'bad',len(bad),bad[:2],'crashes',crashes,'big',big,'engines',len(eng())); assert not bad and big==[6_000_000]*2
    # crash seen by status and other streams
    o={}
    t=threading.Thread(target=lambda:o.update(r=m('POST','/v1/query',b'select crash_now',**{'Iceblood-Query-Id':'z1','Iceblood-Max-Streams':'4'})[:2])); t.start(); time.sleep(.1)
    print(m('GET','/v1/query/z1')[:2],m('GET','/v1/query/z1/1')[:2]); t.join(); print(o['r'],m('GET','/v1/query/z1')[:2])
# engine killed while it sends
c=http.client.HTTPConnection(*H,timeout=60); c.request('POST','/v1/query',b'select * from s.lineitem',{'Iceblood-Query-Id':'z2','Iceblood-Max-Streams':'4'}); r=c.getresponse(); r.read(1000)
for p in eng(): os.kill(int(p),signal.SIGKILL)
try: r.read(); raise SystemExit('read whole from a killed engine')
except http.client.IncompleteRead: print('incomplete, good')
print(m('GET','/v1/query/z2')[:2],m('GET','/v1/query/z2/2')[:2],m('POST','/v1/query',b'select 1')[0])
# a client that leaves while its query runs
s=__import__('socket').create_connection(H); q=b'select count(*) from s.lineitem a, s.lineitem b where a.price < b.price and a.q > b.q'
s.sendall(b'POST /v1/query HTTP/1.1\r\nIceblood-Query-Id: gone\r\nContent-Length: %d\r\n\r\n'%len(q)+q); time.sleep(1); print(m('GET','/v1/query/gone')[1]); s.close(); time.sleep(.2); r=m('GET','/v1/query/gone')[1]; print(r); assert b'cancelled' in r
L=[]
for _ in range(200): t=time.perf_counter(); m('POST','/v1/query',b'select 1'); L.append(time.perf_counter()-t)
print('select 1 median ms',sorted(L)[100]*1e3)
