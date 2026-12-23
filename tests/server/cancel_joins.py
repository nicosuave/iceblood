import http.client,time,threading
def m(me,p,b=None,**h):
    c=http.client.HTTPConnection('127.0.0.1',8123,timeout=30); c.request(me,p,b,h); r=c.getresponse(); return r.status,r.read()
S=['select count(*) from s.lineitem a, s.lineitem b where a.price < b.price and a.q > b.q',
 'select count(*) from s.lineitem a left join s.lineitem b on a.price < b.price and a.q > b.q',
 'select count(*) from s.lineitem a where exists (select 1 from s.lineitem b where a.q = b.q and a.price < b.price - 1e9)',
 'select a.mode, sum(b.price) from s.lineitem a join s.lineitem b on a.q = b.q group by 1']
for i,s in enumerate(S*2):   # twice as many as slots
    o={}
    def go():
        try: o['r']=m('POST','/v1/query',s.encode(),**{'Iceblood-Query-Id':f'j{i}'})
        except Exception as e: o['r']=repr(e)
        o['t']=time.time()
    t=threading.Thread(target=go); t.start(); time.sleep(2.5); st=m('GET',f'/v1/query/j{i}'); d=time.time(); m('DELETE',f'/v1/query/j{i}'); t.join()
    assert b'running' in st[1] and o['r'][0]==499 and o['t']-d<1,(st,o)
    print(i,st[1][:40],o['r'][0],'%.3f s after DELETE'%(o['t']-d))
assert m('POST','/v1/query',b'select 1')[0]==200
