from place import HERE
import sys; BINX=sys.argv[1]; q0=sys.stdin.read().strip(); sys.argv=['x',BINX,'0','0']
exec(open(HERE+'/fuzz.py').read().split("if __name__")[0])
import re,threading
k=lambda rs:collections.Counter(tuple(norm(v) for v in r) for r in rs)
def bad(q):
    cur=con.cursor(); tm=threading.Timer(4,cur.interrupt); tm.start()
    try: e=[[txt(v) for v in r] for r in cur.execute(q).fetchmany(100000)]
    except Exception: return False
    finally: tm.cancel()
    if len(e)>=100000: return False
    st,g=ours(q)
    return st=='ok' and k(e)!=k(g)
assert bad(q0)
t=re.findall(r"'(?:[^']|'')*'|\w+(?:\.\w+)?|\S|\s+",q0); n=len(t)//2
import time; T0=time.time()
while n>=1 and time.time()-T0<200:
    i=0; hit=False
    while i<len(t):
        c=t[:i]+t[i+n:]
        if bad(''.join(c)): t=c; hit=True
        else: i+=max(1,n//2) if n>8 else 1
    if n==1 and not hit: break
    n=n if (hit and n<=8) else n-1 if 1<n<=24 else max(1,n//2)
print(''.join(t))
