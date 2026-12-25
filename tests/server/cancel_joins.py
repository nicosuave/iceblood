import http.client,os,subprocess,time,threading
def m(me,p,b=None,**h):
    c=http.client.HTTPConnection('127.0.0.1',8123,timeout=30); c.request(me,p,b,h); r=c.getresponse(); return r.status,r.read()
S=['select count(*) from s.lineitem a, s.lineitem b where a.price < b.price and a.q > b.q',
 'select count(*) from s.lineitem a left join s.lineitem b on a.price < b.price and a.q > b.q',
 'select count(*) from s.lineitem a where exists (select 1 from s.lineitem b where a.q = b.q and a.price + b.price < 0)',
 'select count(*) from s.lineitem a join s.lineitem b on a.q = b.q and a.price < b.price and a.price * 1.1 > b.price',
 'select a.mode, sum(b.price) from s.lineitem a join s.lineitem b on a.q = b.q group by 1']
def engines(): return set(subprocess.run(['pgrep','-f','--',f"^{os.environ['ICEBLOOD']} serve --as-engine"],capture_output=True,text=True).stdout.split())
for s in S: m('POST','/v1/query',s.replace('s.lineitem a','(select * from s.lineitem limit 10) a').encode())
before=engines()
for i,s in enumerate(S*3):   # more than slots; the first ones while the build side is read and sorted
    wait=(.2,.4,1.5)[i//len(S)]
    o={}
    def go():
        try: o['r']=m('POST','/v1/query',s.encode(),**{'Iceblood-Query-Id':f'j{i}'})
        except Exception as e: o['r']=repr(e)
        o['t']=time.time()
    t=threading.Thread(target=go); t.start(); time.sleep(wait); st=m('GET',f'/v1/query/j{i}'); d=time.time(); m('DELETE',f'/v1/query/j{i}'); t.join()
    assert b'running' in st[1] and o['r'][0]==499 and o['t']-d<1,(st,o)
    print(i,st[1][:40],o['r'][0],'%.3f s after DELETE'%(o['t']-d))
assert m('POST','/v1/query',b'select 1')[0]==200
# One that doesn't stop is killed after 5 seconds.
assert before<=engines()
