import http.client,time,threading
def run(n,bad,L):
    c=http.client.HTTPConnection('127.0.0.1',8123,timeout=60)
    for i in range(n):
        t=time.perf_counter(); c.request('POST','/v1/query',b'select 1'); r=c.getresponse(); r.read(); L.append(time.perf_counter()-t)
        if r.status!=200: bad.append((i,r.status))
bad=[];L=[]; run(5000,bad,L); print('one after another: refused',len(bad),bad[:1],'ms first 500 %.2f last 500 %.2f'%(sum(L[:500])/.5,sum(L[-500:])/.5))
assert not bad
bad=[];L=[]; T=[threading.Thread(target=run,args=(600,bad,L)) for _ in range(8)]; [t.start() for t in T]; [t.join() for t in T]; print('8 at once: refused',len(bad)); assert not bad
