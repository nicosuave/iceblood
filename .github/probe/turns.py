import json,sys
p=json.loads(open(sys.argv[1]).read().split('\n')[0]); L=[]
def f(s,d,par):
    a={k.replace('iceblood.',''):v for k,v in s['attributes'].items()}; t=s['start_ns']/1e6; e=t+s['elapsed_ns']/1e6
    if s['name'] in('turn','look up','load roots','connect','GET','HEAD','POST'): L.append((t,e,s['name'],a,par))
    elif len(sys.argv)<3: print('%s%s %.0f-%.0f'%(' '*d,s['name'],t,e))
    for c in s['spans']: f(c,d+1,s['name'])
for s in p['spans']: f(s,0,'')
for t,e,n,a,par in sorted(L,key=lambda x:x[0]):
    if n=='turn' : print('%.0f-%.0f turn loop %s '%(t,e,a['loop'])+' '.join('%s %.1f'%(k[:-3],v/1e6) for k,v in a.items() if k.endswith('_ns') and v>1e5),'events',a['events'],'busy',a['busy'],'|',par)
    elif n in('look up','load roots') and e-t>.3: print('%.0f-%.0f %s %.1f ms loop %s'%(t,e,n,e-t,a['loop']))
from collections import Counter
g=[x for x in L if x[2]=='connect']; print(len(g),'connects, wanted',Counter(str(x[3].get('wanted')) for x in g),'by loop',sorted(Counter(x[3]['loop'] for x in g).items()))
q=lambda v:(sorted(v)[len(v)//2],max(v)) if v else 0
print('hello ms med/max',q([x[3]['hello_ns']/1e6 for x in g]),'steps ms med/max',q([x[3]['steps_ns']/1e6 for x in g]),'steps',q([x[3]['steps'] for x in g]))
