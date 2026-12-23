# reduces a query by dropping pieces while the failure stays: red.py BIN MARK [OPTS] < query
from place import TESTS
import sys,subprocess,re
BIN,mark=sys.argv[1:3]; opts=sys.argv[3].split() if len(sys.argv)>3 else []
def bad(q):
    try: p=subprocess.run([BIN,'--warehouse',f'{TESTS}/fuzz/lake',*opts,q],capture_output=True,text=True,timeout=25)
    except subprocess.TimeoutExpired: return False
    return p.returncode!=0 and (mark in p.stderr)
q=sys.stdin.read().strip(); assert bad(q),'not failing'
T=lambda q: re.findall(r"'(?:[^']|'')*'|\w+(?:\.\w+)?|\S|\s+",q)
t=[x for x in T(q)]
n=max(1,len(t)//2)
while n>=1:
    i=0; hit=False
    while i<len(t):
        c=t[:i]+t[i+n:]
        if bad(''.join(c)): t=c; hit=True
        else: i+=max(1,n//2) if n>8 else 1
    if n==1 and not hit: break
    n=n if (hit and n<=8) else n-1 if 1<n<=24 else max(1,n//2)
print(''.join(t))
