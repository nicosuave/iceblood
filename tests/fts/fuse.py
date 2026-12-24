# fuse.py BIN SEED N: a table with random texts and vectors and an index on each, over which N random text and vector rankings are fused by
# fuse(..), with ties, nulls and rows that only one ranking has. The two queries are also run by themselves, and their rows fused here. It
# prints how many of the statements took their rows from both indexes.
import csv,io,math,random,subprocess,sys,tempfile
B,S,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(S); D=tempfile.mkdtemp(prefix='fuse'); V=['w%d'%i for i in range(40)]
def run(q,*o):
    r=subprocess.run([B,'--folder',D,*o,q],capture_output=True,text=True)
    if r.returncode: raise SystemExit(f'seed {S}: {q}\n{r.stderr}')
    return list(csv.reader(io.StringIO('\n'.join(l for l in r.stdout.split('\n') if not l.startswith('time_us'))))),r.stderr+r.stdout
def words(n): return ' '.join(R.choices(V,[1/(i+1) for i in range(len(V))],k=n))
def vec(): return '['+', '.join('%.2f'%R.gauss(0,1) for _ in range(8))+']'
run('create table t (id int, g int, s varchar, v float[])')
for k in range(3): run('insert into t values '+', '.join(f"({k*400+i}, {i%7}, {'null' if R.random()<.1 else repr(words(R.choice([1,3,9])))}, {vec()})" for i in range(400)))
run('create index on t using text (s)'); run('create index on t using ivf (v)')
def num(x): return None if x in ('','NULL') else float(x)
def share(rows,high,rrf):
    vs=[v for _,v in rows if v is not None]; out={}
    for key,v in rows:
        if v is None: x=0
        elif rrf is not None: x=1/(rrf+1+sum(w>v if high else w<v for w in vs))
        else: lo,hi=min(vs),max(vs); x=.5 if lo==hi else ((v-lo) if high else (hi-v))/(hi-lo)
        out[key]=max(x,out.get(key,0))
    return out
bad=both=0
for k in range(N):
    n,m=R.choice([1,5,30,100]),R.choice([1,5,30,100]); w=words(R.choice([1,2,3])); how=R.choice(['minmax','minmax','rrf']); key=R.choice(['id','id','id, g','id as v0','id as \"a#v\"'])
    t=f"select {key}, bm25(s, '{w}') as score from t order by score desc nulls last, id limit {n}"
    d=f"select {key}, approx_list_distance(v, {vec()}) as dist from t order by dist limit {m}"
    weight,c=R.choice([0,.3,.7,1]),R.choice([1,60]); o=R.choice(['',f", method => 'minmax', weight => {weight}"]) if how=='minmax' else R.choice([", method => 'rrf'",f", method => 'rrf', k => {c}"])
    if 'weight' not in o: weight=.7
    if 'k =>' not in o: c=60
    got,told=run(f"select * from fuse(({t}), ({d}){o})",'--stats'); both+='text index chose' in told and 'scan t: 1200' not in told
    names=[[c.split(' ')[-1].strip('"') for c in key.split(', ')]+['score','first_score','second_score']]
    rows=[[(tuple(r[:-1]),num(r[-1])) for r in run(q)[0][1:]] for q in (t,d)]
    a,b=[share(r,h,c if how=='rrf' else None) for r,h in zip(rows,(True,False))]
    x,y=(1,1) if how=='rrf' else (1-weight,weight)
    want={i:a.get(i,0)*x+b.get(i,0)*y for i in a.keys()|b.keys()}
    have={tuple(r[:-3]):float(r[-3]) for r in got[1:]}
    if got[:1]!=names or have.keys()!=want.keys() or any(abs(have[i]-want[i])>1e-12 for i in want): bad+=1; print(f'BAD seed {S}: {t} | {d} | {o}')
print(f'seed {S}: {N} fused rankings {bad} bad, {both} from both indexes'); sys.exit(bad>0)
