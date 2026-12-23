# Logs when each request passes and how much came back. Forwards to the simulated store.
from place import TESTS
import socket,threading,time,sys,re
t0=time.time(); lock=threading.Lock(); log=open(f'{TESTS}/reqs.txt','w')
def pump(a,b,up,st):
    while True:
        try: d=a.recv(1<<18)
        except OSError: break
        if not d: break
        now=time.time()
        if up:
            for m in re.finditer(rb'(GET|HEAD) (\S+) HTTP',d):
                r=re.search(rb'[Rr]ange: bytes=(\S+)',d[m.start():]); st.append((now,m[2].decode()[-70:],r[1].decode() if r else 'all'))
        elif st:
            s=st.pop(0)
            with lock: log.write(f'{s[0]:.4f} {now-s[0]:.3f} {s[2]:>22} {s[1]}\n'); log.flush()
        try: b.sendall(d)
        except OSError: break
    for x in (a,b):
        try: x.shutdown(2)
        except OSError: pass
s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.bind(('127.0.0.1',9101)); s.listen(200)
while True:
    c,_=s.accept(); u=socket.create_connection(('127.0.0.1',9100)); st=[]
    for x in (c,u): x.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
    threading.Thread(target=pump,args=(c,u,True,st),daemon=True).start(); threading.Thread(target=pump,args=(u,c,False,st),daemon=True).start()
