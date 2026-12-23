# tl.py BIN LAKE QUERY.sql: how many workers are busy over a query's run, and its top functions. $PERF names perf.
from place import TESTS
import os,re,collections,subprocess,sys
P=os.environ.get('PERF','perf'); b,lake,f=sys.argv[1:4]
r=subprocess.run([P,'record','-e','cpu-clock','-F','5000','-o',f'{TESTS}/p6',b,'--repeat','5','--warehouse',lake,'--file',f],capture_output=True,text=True)
T=int(re.findall(r'time_us=(\d+)',r.stdout+r.stderr)[-1])/1e6
L=[]
for l in subprocess.run([P,'script','-i',f'{TESTS}/p6','-F','tid,time,ip,sym'],capture_output=True,text=True).stdout.split('\n'):
    m=re.match(r'\s*(\d+)\s+([\d.]+):\s+([0-9a-f]+)\s+(.*)',l)
    if m: L.append((int(m[1]),float(m[2]),re.sub(r'\$[0-9a-f]+$','',m[4]).replace('blood$','')[:44]))
T0=L[-1][1]-T; B=T/28
b=collections.defaultdict(lambda:collections.defaultdict(collections.Counter))
for t,x,s in L:
    if x>=T0: b[int((x-T0)/B)][t][s]+=1
for k in sorted(b):
    busy=[sum(c.values())/(B*5000) for c in b[k].values()]; tot=sum((c for c in b[k].values()),collections.Counter())
    print(f'{k*B*1000:4.0f}ms busy {sum(x for x in busy if x>.2):.1f}',', '.join(f'{n} {c}' for n,c in tot.most_common(4)))
