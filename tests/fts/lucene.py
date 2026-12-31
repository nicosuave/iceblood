# lucene.py TABLE OUT NAME=BIN..: rankings over a table of (id, text) such as hn.py's in Lucene and in builds of iceblood, in the image of lucene/Dockerfile.
# TABLE is a table's directory with Parquet files in data/, OUT a directory for the indexes. Both have the same words, k1 = 1.2 and b = 0.75, and
# give the ids and scores of the best 10 and 100 rows. Everything is on a local disk and warm, one query at a time.
#   Lucene, in one Java process: its default merging and then one segment; one thread, and THREADS over its own slices and, where that is one
#   slice, over a segment cut in THREADS parts. The time is that of the search and of reading the ids, after WARMUP rounds over all queries.
#   iceblood: one process a query and number of workers, --repeat; the time is that of the whole statement, planning included.
# The systems take turns, ROUNDS times. Prints medians over all runs. A second table says how far the best rows agree, and whether what differs is explained by
# Lucene's norms, which round lengths over 40 words: the scores are computed again here with such lengths, from the counts in the texts.
# Environment: THREADS (4), ROUNDS (3), RUNS (30), WARMUP (200), QUERIES (a file with one a line), JAVA (options, default a heap of 3 GB and its vector module).
import collections,csv,glob,io,json,math,os,re,resource,shutil,struct,subprocess,sys,time,pyarrow.parquet as pq,numpy as np
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__))); import ref
T,OUT=sys.argv[1:3]; BINS=[x.split('=',1) for x in sys.argv[3:]]; E=lambda n,d: int(os.environ.get(n,d)); THREADS,ROUNDS,RUNS,WARMUP=E('THREADS',4),E('ROUNDS',3),E('RUNS',30),E('WARMUP',200)
JAVA=['java',*os.environ.get('JAVA','-Xmx3g -Xms3g --add-modules jdk.incubator.vector').split(),'-cp','/opt/lucene/lucene-core.jar:/opt/lucene/classes','Bench']
SHORT=['the','python','garbage collector','postgres vacuum','the best database','how to learn rust']
LONG=['what is the best way to store time series data','python async performance compared with go and rust for network services',
    'why does the garbage collector of my program pause for so long when the heap is large and most objects are still in use']
Q=open(os.environ['QUERIES']).read().splitlines() if 'QUERIES' in os.environ else SHORT+LONG; TOPS=(10,100)
FILES=sorted(glob.glob(T+'/data/*.parquet')); name=os.path.basename(T); os.makedirs(OUT,exist_ok=True)
def batches():
    for f in FILES: yield from pq.ParquetFile(f).iter_batches(20_000,columns=['id','text'])
def size(p): return sum(os.path.getsize(os.path.join(a,f)) for a,_,fs in os.walk(p) for f in fs)/1e6
def java(*a,**k): return subprocess.run([*JAVA,*map(str,a)],check=True,stderr=subprocess.PIPE,**k)
# Lucene's indexes.
for d in ('default','one'):
    if os.path.exists(f'{OUT}/{d}.done'): continue
    shutil.rmtree(f'{OUT}/{d}',ignore_errors=True); t=time.time()
    if d=='default':
        p=subprocess.Popen([*JAVA,'build',f'{OUT}/{d}',str(THREADS)],stdin=subprocess.PIPE)
        for b in batches():
            o=[]
            for i,x in zip(b['id'].to_pylist(),b['text'].to_pylist()):
                x=None if x is None else x.encode(); o.append(struct.pack('>qi',i,-1 if x is None else len(x))+(x or b''))
            p.stdin.write(b''.join(o))
        p.stdin.close()
        if p.wait(): sys.exit('no index')
    else: shutil.copytree(f'{OUT}/default',f'{OUT}/one'); java('merge',f'{OUT}/one')
    open(f'{OUT}/{d}.done','w').write(f'{time.time()-t:.1f} s{", through Python" if d=="default" else " more"}, {size(f"{OUT}/{d}"):.0f} MB')
for d in ('default','one'): print(f'Lucene index, {d}:',open(f'{OUT}/{d}.done').read())
# iceblood's: a copy of the metadata gets the index.
def run(b,*o):
    r=subprocess.run([b,'--folder',OUT+'/lake',*o],capture_output=True,text=True)
    if r.returncode: sys.exit(r.stderr)
    return r
m=f'{OUT}/lake/{name}/metadata'
if not os.path.exists(m):
    os.makedirs(m); shutil.copy(sorted(glob.glob(T+'/metadata/*.metadata.json'))[-1],m+'/v1.metadata.json'); open(m+'/version-hint.text','w').write('1')
    t=time.time(); run(BINS[0][1],f'create index on {name} using text (text)'); t=time.time()-t
    s=list(csv.DictReader(io.StringIO(run(BINS[0][1],f'show indexes from {name}').stdout)))[0]; print(f"iceblood index: {t:.1f} s, {int(s['bytes'])/1e6:.0f} MB, {s['parts']} parts",flush=True)
took=collections.defaultdict(list); best={}
def lucene(d,n,how):
    r=java('run',f'{OUT}/{d}',n,','.join(map(str,TOPS)),RUNS,WARMUP,how,input='\n'.join(Q),stdout=subprocess.PIPE,text=True); lines=[json.loads(x) for x in r.stdout.splitlines()]
    label=f'Lucene {d}, {n}'+(' split' if how=='split' else '')
    if label not in heads: heads[label]=lines[0]; print(label,lines[0],r.stderr.strip().splitlines()[-1:],flush=True)
    for x in lines[1:]: took[label,x['query'],x['top']]+=x['us']; best[label,x['query'],x['top']]=list(zip(x['ids'],x['scores']))
def ours(label,b,n):
    for k in TOPS:
        for i,q in enumerate(Q):
            r=run(b,'--workers',str(n),'--repeat',str(RUNS+5),f"select id, bm25(text, '{q}') r from {name} order by r desc nulls last limit {k}"); us=[int(x) for x in re.findall(r'time_us=(\d+)',r.stdout+r.stderr)]
            assert len(us)==RUNS+5,r.stderr
            took[f'{label}, {n}',i,k]+=us[5:]; rows=list(csv.reader(io.StringIO(r.stdout)))[1:k+1]; best[f'{label}, {n}',i,k]=[(int(a),float(s)) for a,s in rows if s and s!='NULL']
heads={}
for _ in range(ROUNDS):
    for d in ('one','default'):
        lucene(d,1,'whole'); lucene(d,THREADS,'whole')
    lucene('one',THREADS,'split')
    for l,b in BINS: ours(l,b,1); ours(l,b,THREADS)
labels=list(dict.fromkeys(l for l,_,_ in took))
for k in TOPS:
    print(f'\ntop {k}, median ms (95th percentile)\n| query | '+' | '.join(labels)+' |\n|---|'+'---:|'*len(labels))
    for i,q in enumerate(Q): print(f'| {q} | '+' | '.join(f'{np.median(took[l,i,k])/1e3:.2f} ({np.percentile(took[l,i,k],95)/1e3:.2f})' for l in labels)+' |')
    print('| geometric mean of the medians | '+' | '.join(f'{math.exp(np.mean([math.log(np.median(took[l,i,k])/1e3) for i in range(len(Q))])):.2f}' for l in labels)+' |')
# What the formula gives, with exact lengths and with Lucene's.
def rounded(n):
    """SmallFloat.byte4ToInt(intToByte4(n)): lengths up to 40 as they are, then four significant bits of what is over 24."""
    if n<24: return n
    x=n-24
    if x<16: return n
    s=x.bit_length()-4; return 24+(x>>s<<s)
want=sorted({w for q in Q for w in ref.words(q)}); at={w:i for i,w in enumerate(want)}; N=words=0; df=[0]*len(want); ids=[]; lens=[]; tf=[]
import pyarrow as pa,pyarrow.compute as pc
for b in batches():
    for i,x in zip(b['id'].to_pylist(),b['text'].to_pylist()):
        if x is None: continue
        w=ref.words(x) if not x.isascii() else re.findall('[a-z0-9]+',x.lower())
        N+=1; words+=len(w); c=[(at[y],n) for y,n in collections.Counter(w).items() if y in at]
        for y,_ in c: df[y]+=1
        if c: ids.append(i); lens.append(len(w)); tf.append(c)
empty=N-heads[labels[0]]['docs']; told=heads[labels[0]]['words']; print(f'\n{N} texts of {words} words here; Lucene has {heads[labels[0]]["docs"]} and {told}: it leaves out {empty} texts without a word')
# ref.py splits words at the vowel signs of some scripts, which count as letters to both systems.
if abs(told-words)>words/1e5: sys.exit('not the same words')
words=told
flat=np.array([(r,y,n) for r,c in enumerate(tf) for y,n in c],dtype=np.int64); lens=np.array(lens); ids=np.array(ids); short=np.array([rounded(int(n)) for n in lens])
def formula(q,lengths,docs):
    s=np.zeros(len(ids)); avg=words/docs
    for w in ref.words(q):
        x=flat[flat[:,1]==at[w]]; r=x[:,0]; idf=math.log(1+(docs-df[at[w]]+.5)/(df[at[w]]+.5)); np.add.at(s,r,idf-idf/(1+x[:,2]/(1.2*(.25+.75*lengths[r]/avg))))
    return s
def fits(got,s,k,eps):
    """Whether the rows have the scores of the formula, and no row outside has a better one."""
    place={int(i):r for r,i in enumerate(ids)}; r=[place[i] for i,_ in got]; bar=np.partition(s,-k)[-k] if len(s)>=k else 0
    return all(abs(s[x]-v)<=eps*max(1,v) for x,(_,v) in zip(r,got)) and all(s[x]>=bar-eps*max(1,bar) for x in r)
print('\n| query | top | rows in both | iceblood is the formula with exact lengths | Lucene is the formula with rounded lengths | rows of Lucene that exact lengths would choose |\n|---|---:|---:|---|---|---:|')
a=f'{BINS[0][0]}, 1'; z='Lucene one, 1'
for i,q in enumerate(Q):
    e,l=formula(q,lens,N),formula(q,short,N-empty)
    for k in TOPS:
        A,Z=best[a,i,k],best[z,i,k]; bar=np.partition(e,-k)[-k]; place={int(x):r for r,x in enumerate(ids)}
        print(f'| {q} | {k} | {len({x for x,_ in A}&{x for x,_ in Z})} | {fits(A,e,k,1e-9)} | {fits(Z,l,k,1e-5)} | {sum(e[place[x]]>=bar-1e-9 for x,_ in Z)} |')
for l in labels:
    for i in range(len(Q)):
        for k in TOPS:
            o=a if l.startswith(tuple(n for n,_ in BINS)) else z
            if any(abs(x[1]-y[1])>1e-5*max(1,y[1]) for x,y in zip(best[l,i,k],best[o,i,k])): print('SCORES DIFFER',l,'and',o,Q[i],k)
