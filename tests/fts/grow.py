# grow.py BIN SEED N [OLD]: a table that gets N random changes (rows added, deleted by file and by row, updated, compacted) with REINDEX in
# between, and after each a few searches and rankings with the text indexes and without, which must say the same. It prints how many
# parts the indexes ended with, and how often the index chose the best rows.
# With OLD, an older iceblood, that one makes the first parts and half of the changes, so that parts in an older form are read, joined, and
# rewritten by REINDEX, after which another REINDEX must find nothing to do.
import json,os,random,subprocess,sys,tempfile
B,S,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(S); OLD=(sys.argv+[None]*4)[4]; D=tempfile.mkdtemp(prefix='grow'); V=['w%d'%i for i in range(40)]+['Ünder','数据','a1']
def run(q,*o,by=B):
    r=subprocess.run([by,'--folder',D,*o,q],capture_output=True,text=True)
    if r.returncode: raise SystemExit(f'{q}\n{r.stderr}')
    return [l for l in r.stdout.split('\n') if not l.startswith('time_us')],r.stderr
def words(n): return ' '.join(R.choices(V,[1/(i+1) for i in range(len(V))],k=n))
def text(): return 'null' if R.random()<.06 else "'"+words(R.choice([0,1,3,8,30]))+"'"
def meta():
    m=D+'/t/metadata/'; v=max(int(f[1:-14]) for f in os.listdir(m) if f.startswith('v') and f.endswith('.metadata.json')); return json.load(open(f'{m}v{v}.metadata.json'))
def parts():
    all=[b['properties'] for k,v in meta()['properties'].items() if k.startswith('iceblood.blobs.') for b in json.loads(v) if b['type'].startswith('iceblood-text')]; ids=[p['id'] for p in all if 'id' in p]
    if len(ids)!=len(set(ids)): raise SystemExit(f'seed {S}: two parts have the same name')
    gone={x for p in all for x in p.get('replaces','').split()}; return len([p for p in all if p.get('id') not in gone])
run('create table t (id int, s varchar, x varchar)'); last=0
def write(q): run(q,by=OLD if OLD and R.random()<.5 else B)
def add(n):
    global last
    write('insert into t values '+', '.join(f'({last+i}, {text()}, {text()})' for i in range(n))); last+=n
def step():
    a=R.randrange(last); k=R.random()
    if k<.45: add(R.choice([1,5,40,300]))
    elif k<.7: write('reindex t')
    elif k<.8: write(f'delete from t where id between {a} and {a+R.choice([3,60,400])}')
    elif k<.88: write(f'delete from t where id % {R.randint(3,30)} = 1')
    elif k<.95: write(f'update t set s = {text()} where id % 50 = {R.randrange(50)}')
    else: write("call system.rewrite_data_files('t')")
add(300); [run(f'create index on t using text {c}',by=OLD or B) for c in ['(s)','(x) with (positions = false)']]; bad=chose=asked=tops=0
for k in range(N):
    step()
    for c in 'sx':
        w=words(R.choice([1,2,3])); f=f"bm25({c}, '{w}')"
        for q in [f'select id, {f} r from t order by r desc nulls last, id limit {R.choice([1,5,20])}',f"select id from t where {R.choice(['hasAnyTokens','hasAllTokens','hasPhrase'])}({c}, '{w}') order by id"]:
            asked+=1; a,b=run(q)[0],run(q,'--without','text-index')[0]
            if a!=b: bad+=1; print('BAD',f'seed {S} change {k}:',q)
            if 'limit' in q: tops+=1; chose+='the text index chose' in ' '.join(map(str,run(q,'--stats')))
if OLD:
    run('reindex t'); m=meta(); run('reindex t')
    if meta()!=m: bad+=1; print(f'BAD seed {S}: REINDEX wrote parts again that were current')
print(f'seed {S}: {asked} questions {bad} bad, {chose} of {tops} rankings with rows that the index chose, {parts()} parts at the end')
sys.exit(bad>0)
