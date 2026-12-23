# a store that moves to another address while the server runs. dns.py BIN
from place import DATA,S3SIM
import urllib.error,subprocess,sys,time,urllib.request as U,os
RELAY='''
import socket,sys,threading
s=socket.create_server((sys.argv[1],9300)); 
def pump(a,b):
    try:
        while d:=a.recv(65536): b.sendall(d)
    except OSError: pass
    for x in(a,b):
        try: x.shutdown(2)
        except OSError: pass
while 1:
    c,_=s.accept(); d=socket.create_connection(('127.0.0.1',9310)); [threading.Thread(target=pump,args=p,daemon=True).start() for p in((c,d),(d,c))]
'''
old=open('/etc/hosts').read()
def point(ip): open('/etc/hosts','w').write(old.rstrip('\n')+f'\n{ip} store.test\n')
ps=[]
def go(*a,**k): p=subprocess.Popen(a,stdout=subprocess.DEVNULL,**k); ps.append(p); return p
try:
    point('127.0.0.2'); go(S3SIM,'--port','9310',DATA); one=go(sys.executable,'-c',RELAY,'127.0.0.2'); go(sys.executable,'-c',RELAY,'127.0.0.3'); time.sleep(.5)
    go(sys.argv[1],'serve','--listen','127.0.0.1:8199','--warehouse','s3://wh',env={'PATH':'/usr/bin','AWS_ENDPOINT_URL':'http://store.test:9300'},stderr=subprocess.DEVNULL); time.sleep(1)
    def ask(q):
        t=time.time()
        try: r=U.build_opener(U.ProxyHandler({})).open(U.Request('http://127.0.0.1:8199/v1/query',data=q.encode()),timeout=50); b=r.read(); print(q,r.status,len(b),f'{time.time()-t:.2f}s')
        except urllib.error.HTTPError as e: print(q,e.code,e.read()[:200],f'{time.time()-t:.2f}s')
        except Exception as e: print(q,'failed:',e,f'{time.time()-t:.2f}s')
    ask('select sum(a) from kn5_0'); point('127.0.0.3'); one.kill(); time.sleep(6); ask('select sum(a) from kn5_1'); ask('select sum(a) from kn6_0')
finally:
    open('/etc/hosts','w').write(old); [p.kill() for p in ps]
