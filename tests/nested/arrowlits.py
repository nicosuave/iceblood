from place import TESTS
import urllib.request,pyarrow as pa,subprocess,sys,time
s=subprocess.Popen([sys.argv[1],'serve','--listen','127.0.0.1:8199','--warehouse',f'{TESTS}/dflt/d']); time.sleep(1); bad=0
for q,w in [("select [] a",{'a':[]}),("select [null] a,1 b",{'a':[None],'b':1}),("select {'a':null,'b':[1]} a",{'a':{'a':None,'b':[1]}}),("select [[],[null],null] a, map {} m, [2] n",{'a':[[],[None],None],'m':[],'n':[2]}),("select map{'a':[1.5,null]} m, [{'x':1},null] s, 7 z",None)]:
    b=urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request('http://127.0.0.1:8199/v1/query',data=q.encode(),method='POST')).read()
    t=pa.ipc.open_stream(b).read_all(); t.validate(full=True); r=t.to_pylist()[0]; ok=w is None or r==w; bad+=not ok; print(ok,q,r)
s.kill(); sys.exit(bool(bad))
