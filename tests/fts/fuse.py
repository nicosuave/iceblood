# fuse.py BIN SEED N: a table with random texts and vectors and an index on each, over which N random text and vector rankings are fused by
# fuse(..), with ties, nulls and rows that only one ranking has. The two queries are also run by themselves, and their rows fused here. A
# text ranking has only rows with a word, which a plain bm25 query gives a score other than 0. Another score may be 0. It prints how many of
# the statements took their rows from both indexes, and how many had a text ranking with fewer matches than its limit.
import csv,io,math,random,subprocess,sys,tempfile
B,S,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(S); D=tempfile.mkdtemp(prefix='fuse'); V=['w%d'%i for i in range(40)]
RARE=['rare%d'%i for i in range(4)]
def run(q,*o):
    r=subprocess.run([B,'--folder',D,*o,q],capture_output=True,text=True)
    if r.returncode: raise SystemExit(f'seed {S}: {q}\n{r.stderr}')
    return list(csv.reader(io.StringIO('\n'.join(l for l in r.stdout.split('\n') if not l.startswith('time_us'))))),r.stderr+r.stdout
def words(n): return ' '.join(RARE[R.randrange(4)] if R.random()<.004 else R.choices(V,[1/(i+1) for i in range(len(V))])[0] for _ in range(n))
def text(): return 'null' if R.random()<.1 else repr(words(R.choice([1,3,9])))
def vec(): return '['+', '.join('%.2f'%(0 if R.random()<.1 else R.gauss(0,1)) for _ in range(8))+']'
run('create table t (id int, g int, s varchar, title varchar, v float[])')
for k in range(3): run('insert into t values '+', '.join(f"({k*400+i}, {i%7}, {text()}, {text()}, {vec()})" for i in range(400)))
run('create index on t using text (s)'); run('create index on t using text (title)'); run('create index on t using ivf (v)')
def num(x): return None if x in ('','NULL') else float(x)
def share(rows,high,rrf):
    vs=[v for _,v in rows if v is not None]; out={}
    for key,v in rows:
        if v is None: x=0
        elif rrf is not None: x=1/(rrf+1+sum(w>v if high else w<v for w in vs))
        else: lo,hi=min(vs),max(vs); x=.5 if lo==hi else ((v-lo) if high else (hi-v))/(hi-lo)
        out[key]=max(x,out.get(key,0))
    return out
# A text ranking and whether the highest score is its best.
def text_ranking(key,n):
    w=R.choice([words(1),words(2),words(3),R.choice(RARE),R.choice(RARE)+' '+words(1),'absent','']); a=f"bm25(s, '{w}')"; b=f"bm25(title, '{w}')"
    score=R.choice([a,a,a,f'2 * {a}',f'coalesce({a}, 0) + 0.5 * coalesce({b}, 0)',f"bm25(s, '{w}', 'english')",f"bm25f([title, s], '{w}', [3, 1])",f'{a} * (g + 1)',f'-{a}',f'{a} + 0.0 * {b}'])
    high=score[0]!='-'; order=f"order by score{' desc' if high else ''} nulls last, id limit {n}"
    where=R.choice(['','','where g < 5'])
    form=R.randrange(5) if key=='id' else 4
    if form==0: return f'select id, x as score from (select id, {score} as x from t {where}) {order}',high
    if form==1: return f'select id, max({score}) as score from t {where} group by id {order}',high
    return f'select {key}, {score} as score from t {where} {order}',high
def other_ranking(key,m):
    if R.random()<.2: return f"select {key}, array_inner_product(v, [{', '.join('1' if i==R.randrange(8) else '0' for i in range(8))}]::float[])::double as dist from t order by dist desc nulls last, id limit {m}",True
    return f"select {key}, approx_list_distance(v, {vec()}) as dist from t order by dist limit {m}",False
bad=both=short=0
for k in range(N):
    n,m=R.choice([1,5,30,100]),R.choice([1,5,30,100]); how=R.choice(['minmax','minmax','rrf']); key=R.choice(['id','id','id, g','id as v0','id as \"a#v\"'])
    (t,up),(d,far)=text_ranking(key,n),other_ranking(key,m)
    weight,c=R.choice([0,.3,.7,1]),R.choice([1,60]); o=R.choice(['',f", method => 'minmax', weight => {weight}"]) if how=='minmax' else R.choice([", method => 'rrf'",f", method => 'rrf', k => {c}"])
    if 'weight' not in o: weight=.7
    if 'k =>' not in o: c=60
    got,told=run(f"select * from fuse(({t}), ({d}){o})",'--stats'); both+='text index chose' in told and 'scan t: 1200' not in told
    names=[[c.split(' ')[-1].strip('"') for c in key.split(', ')]+['score','first_score','second_score']]
    rows=[[(tuple(r[:-1]),num(r[-1])) for r in run(q)[0][1:]] for q in (t,d)]
    rows[0]=[(i,x) for i,x in rows[0] if x]; short+=len(rows[0])<n
    a,b=[share(r,h,c if how=='rrf' else None) for r,h in zip(rows,(up,far))]
    x,y=(1,1) if how=='rrf' else (1-weight,weight)
    want={i:a.get(i,0)*x+b.get(i,0)*y for i in a.keys()|b.keys()}
    # A row with a word whose score is null, as a sum with a null has it, is listed with a score of 0.
    scored=lambda i:any(v is not None for r in rows for j,v in r if j==i)
    want={i:x for i,x in want.items() if scored(i)}
    have={tuple(r[:-3]):float(r[-3]) for r in got[1:]}; have={i:x for i,x in have.items() if scored(i) or x!=0}
    if got[:1]!=names or have.keys()!=want.keys() or any(abs(have[i]-want[i])>1e-12 for i in want): bad+=1; print(f'BAD seed {S}: {t} | {d} | {o}')
print(f'seed {S}: {N} fused rankings {bad} bad, {both} from both indexes, {short} with few matches'); sys.exit(bad>0)
