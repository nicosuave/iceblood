from place import TESTS
import sys,random,subprocess,duckdb,csv,io,collections
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
for t in ('uniq','dup','fact'): c.execute(f"create view {t} as from '{TESTS}/late/lake/{t}.parquet'")
def fmt(v): return 'NULL' if v is None else str(v)
def gen():
    D=[R.choice(['uniq','dup','dup']) for _ in range(R.choice([1,1,2]))]; j=['a','b']; R.shuffle(j)
    al=['p','q'][:len(D)]; frm='fact f'; wh=[]
    for t,a,k in zip(D,al,j):
        frm+=f' {R.choice(["join","join","join","left join"])} {t} {a} on f.{k}={a}.k'
    if R.random()<.7: wh.append(f'f.q<{R.choice([3,50,500])}')
    if R.random()<.3: wh.append(f'p.g<>{R.randrange(20)}')
    if R.random()<.15: wh.append("p.name like 'n1%'")
    if R.random()<.15: wh.append("f.b in (select k from uniq where g<5)")
    late=[f'{a}.{x}' for a in al for x in ('name','note','v')]; pick=R.sample(late,R.randrange(1,min(4,len(late))+1))
    W=(' where '+' and '.join(wh)) if wh else ''; lim=R.choice([1,5,20,300]); off=R.choice(['','',f' offset {R.choice([1,7,10**7])}'])
    if R.random()<.65:
        keys=[R.choice(['f.'+j[0],'p.k'])]+([R.choice(['f.'+j[1],'q.k'])] if len(al)>1 else [])+pick
        if R.random()<.2: keys.append('p.g')
        sel=list(keys)
        if R.random()<.2: sel[-1]=f"upper(cast({sel[-1]} as varchar))"
        if R.random()<.2: sel.append(sel[1])
        hv=R.choice(['','','',' having count(*)>2',' having sum(f.x)>0'])
        s=', '.join(sel); o=R.choice(['s desc','s',f'{keys[0]}, s','n desc, s'])
        q=f"select {s}, sum(f.x) s, count(*) n from {frm}{W} group by {', '.join(keys)}{hv} order by {o}"
    else: q=f"select f.id, {', '.join(pick+[pick[0]] if R.random()<.2 else pick)} from {frm}{W} order by {R.choice(['f.x, f.id','f.q desc, f.id','p.g, f.id'])}"
    return q+f' limit {lim}{off}'
bad=ok=used=fell=0
for i in range(N):
    q=gen(); r=subprocess.run([B,*__import__('os').environ.get('OPTS','').split(),'--stats','--warehouse',f'{TESTS}/late/lake',q],capture_output=True,text=True)
    want=[[fmt(v) for v in x] for x in c.execute(q).fetchall()]
    got=[x for x in csv.reader(io.StringIO(r.stdout))][1:]
    fell+='were to wait' in r.stderr+r.stdout; used+=(r.stderr+r.stdout).count('place')>0
    got=got[:len(want)] if r.returncode==0 and len(got)>=len(want) else got
    if r.returncode or got!=want:
        if r.returncode==0 and sorted(got)==sorted(want): ok+=1; continue
        bad+=1; print('BAD',q,r.stderr[-300:] if r.returncode else '',got[:2],want[:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'fell back',fell)
sys.exit(bool(bad))
