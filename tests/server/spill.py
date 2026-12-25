import atexit,tempfile,http.client,threading,time,subprocess,os,signal,glob,pyarrow as pa
B=os.environ['ICEBLOOD']; T=tempfile.mkdtemp()
def m(b,**h):
    c=http.client.HTTPConnection('127.0.0.1',8123,timeout=100)
    try: c.request('POST','/v1/query',b,h); r=c.getresponse(); return r.status,r.read()
    except Exception as e: return repr(e),b''
Q=b'select k, comment, count(*) n, sum(price) p from s.lineitem group by 1,2 order by p desc, k limit 20'
def tree(): return sorted((p,oct(os.stat(p).st_mode)[-3:]) for p in glob.glob(T+'/*'))+[len(glob.glob(T+'/*/*/*/*'))]
def eng(): return [int(x) for x in subprocess.run(['pgrep','-f','--',f'^{B} serve --as-engine'],capture_output=True,text=True).stdout.split()]
def start(*a):
    p=subprocess.Popen([B,'serve','--folder',os.environ.get('ICEBLOOD_TEST_WAREHOUSE','/tmp/iceblood-test-warehouse'),*a]); atexit.register(p.kill); time.sleep(1); return p
def bg(q=Q):
    o={}; t=threading.Thread(target=lambda:o.update(r=m(q))); t.start(); 
    for _ in range(400):
        if tree()[-1]>=2: return t,o
        time.sleep(.005)
    raise AssertionError('nothing spilled')
p=start(); t=time.time(); ref=m(Q); print('no limit',ref[0],round(time.time()-t,2)); 
def hwm(): return [open(f'/proc/{e}/status').read().split('VmHWM:')[1].split('\n')[0].strip() for e in eng()]
print(hwm()); p.kill(); p.wait(); time.sleep(.3)
modes=lambda:{oct(os.stat(d).st_mode)[-3:] for k in ('/*','/*/*','/*/*/*') for d in glob.glob(T+k)}
SMALL=('--memory','100','--cache-memory','64','--temp',T)   # the limit is the sum, so a large cache keeps this query in memory
p=start(*SMALL); t=time.time()
th,o=bg(); print('while running',tree(),modes()); assert modes()=={'700'}; th.join(); print('100 MB',o['r'][0],round(time.time()-t,2),hwm(),'same'); assert pa.ipc.open_stream(o['r'][1]).read_all()==pa.ipc.open_stream(ref[1]).read_all(); print('after',tree())
th,o=bg(); print(tree()[-1]); [os.kill(e,9) for e in eng()]; th.join(); print('engine killed',o['r']); assert o['r'][0]==500 and tree()[-1]==0 and m(b'select 1')[0]==200
th,o=bg(); print(tree()[-1]); p.kill(); p.wait(); th.join(); time.sleep(.5); print('server killed',o['r'][0],tree(),eng()); assert tree()==[0] and not eng()
