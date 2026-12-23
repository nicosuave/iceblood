# tl.py BIN BUCKET FILE.. : cpu used (of 3 cores) and MB received per 50 ms of a cold run over HTTPS
from place import HERE
import subprocess,sys,time,os
b,l=sys.argv[1:3]
def rx():
    for x in open('/proc/net/dev'):
        if x.strip().startswith('lo:'): return int(x.split()[1])
H=os.sysconf('SC_CLK_TCK')
for q in sys.argv[3:]:
    p=subprocess.Popen([HERE+'/ib.sh',b,l,'--file',q],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    t0=time.time(); rows=[]; c0=0; n0=rx(); t=t0
    while p.poll() is None:
        time.sleep(0.05)
        try: s=int(open(f'/proc/{p.pid}/schedstat').read().split()[0])
        except: break
        try: c=sum(int(open(f'/proc/{p.pid}/task/{x}/schedstat').read().split()[0]) for x in os.listdir(f'/proc/{p.pid}/task'))/1e6
        except: continue
        n=rx(); now=time.time(); dt=now-t
        rows.append((round((now-t0)*1e3),(c-c0)/dt/1e3,(n-n0)/dt/1e6)); c0=c;n0=n;t=now
    print(q,' '.join(f'{r[0]}:{r[1]:.1f}/{r[2]:.0f}' for r in rows))
