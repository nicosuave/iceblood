# cmp.py BIN SEED N [scan|index|words]: random word and phrase filters over the table of mk.py, against ref.py.
# `index` makes an index with BIN first, `words` one without positions. The last line tells how many queries
# it served: with an index, a run where that is none checks nothing, and fails.
import sys,json,os,random,re,subprocess,tempfile,pyarrow.parquet as pq,bisect,itertools
sys.path.insert(0,__file__.rsplit('/',1)[0]); import ref,index
B,seed,n=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); how=sys.argv[4] if len(sys.argv)>4 else 'scan'
D=os.path.join(tempfile.gettempdir(),'fts'); lake=D+'/lake'
def stats(x): return [int(k) for k in re.findall(r'searched: (\d+)',x)]
if how!='scan': lake,drop=index.over(B,D,how)
R=random.Random(seed); rows=pq.read_table(D+'/docs.parquet').to_pylist(); V=json.load(open(D+'/vocab.json'))
WS={by:{r['id']:(None if r['s'] is None else ref.stems(r['s'],by)) for r in rows} for by in (None,'english')}; W=WS[None]
S={r['id']:r['s'] or '' for r in rows}
C=list(itertools.accumulate(1/(i+2) for i in range(len(V))))
def some():
    if R.random()<.05: return 'zzzznever'
    return V[bisect.bisect(C,R.random()*C[-1])]
def piece():
    x=W[R.choice(rows)['id']]
    if not x: return some()
    i=R.randrange(len(x)); return ' '.join(x[i:i+R.randrange(1,5)])
def pred():
    # Of words, or of stems.
    by=R.choice([None,None,'english']); more='' if by is None else f", '{by}'"
    k=R.choice(['any','all','phrase','phrase','one','prefix','fuzzy'])
    if k in('prefix','fuzzy'):
        w=''
        while not w: w=(ref.words(some())+[''])[0]
        if k=='prefix': w=w[:R.randrange(1,len(w)+1)]; return f"hasTokenPrefix(s, '{w}')",w,k,None
        w=list(w)
        for _ in range(R.randrange(3)):
            i=R.randrange(len(w)); c=R.choice('abcexyzé7')
            w[i:i+1]=R.choice([[],[c],[w[i],c],[c,w[i]]]); w=w or ['a']
            if R.random()<.3 and len(w)>1: i=R.randrange(len(w)-1); w[i],w[i+1]=w[i+1],w[i]
        w=''.join(w); w=(ref.words(w)+['data'])[0]; e=R.choice([None,0,1,2]); return f"hasTokenFuzzy(s, '{w}'{'' if e is None else f', {e}'})",w,(0 if len(w)<3 else 1 if len(w)<6 else 2) if e is None else e,None
    if k=='one':
        q=some()
        while len(ref.words(q))!=1: q=some()
        return f"hasToken(s, '{q}'{more})",q,'any',by
    q=piece() if k=='phrase' or R.random()<.5 else ' '.join(some() for _ in range(R.randrange(1,4)))
    if R.random()<.2: q=q.upper() if q.isascii() else q
    return f"{dict(any='hasAnyTokens',all='hasAllTokens',phrase='hasPhrase')[k]}(s, '{q}'{more})",q,k,by
def ev(ws,q,k,by):
    if ws is None: return None
    if k=='prefix': return any(x.startswith(q) for x in ws)
    if isinstance(k,int): return any(ref.near(q,x,k) for x in ws)
    b=ref.stems(q,by)
    if not b: return False
    if k=='any': return any(x in ws for x in b)
    if k=='all': return all(x in ws for x in b)
    return any(ws[i:i+len(b)]==b for i in range(len(ws)))
bad=0; hits=0; served=0
for i in range(n):
    p1,q1,k1,b1=pred(); form=R.choice(['one','one','and','or','not','g','andnot','and','like'])
    p2,q2,k2,b2=pred()
    a={r['id']:ev(WS[b1][r['id']],q1,k1,b1) for r in rows}; g={r['id']:r['g'] for r in rows}
    b={r['id']:ev(WS[b2][r['id']],q2,k2,b2) for r in rows} if form in('and','or','andnot') else None
    if form=='one': cond,want=p1,[x for x in a if a[x]]
    elif form=='and': cond,want=f'{p1} and {p2}',[x for x in a if a[x] and b[x]]
    elif form=='or': cond,want=f'{p1} or {p2}',[x for x in a if a[x] or b[x]]
    elif form=='andnot': cond,want=f'{p1} and not {p2}',[x for x in a if a[x] and b[x] is False]
    elif form=='like': cond,want=f"{p1} and length(s) > 60",[x for x in a if a[x] and len(S[x])>60]
    elif form=='not': cond,want=f'not {p1}',[x for x in a if a[x] is False]
    else: cond,want=f'g = 3 and {p1}',[x for x in a if a[x] and g[x]==3]
    cols=R.choice(['id','id, s','count'])
    sql=f'select count(*) from docs where {cond}' if cols=='count' else f'select {cols} from docs where {cond} order by id'
    r=subprocess.run([B,'--folder',lake,'--stats',sql],capture_output=True,text=True)
    import csv,io
    csv.field_size_limit(10**9); got=[x[0] for x in csv.reader(io.StringIO(r.stdout))][1:]
    exp=[str(len(want))] if cols=='count' else [str(x) for x in sorted(want)]
    hits+=len(want); served+=sum(stats(r.stdout+r.stderr))>0
    if got!=exp: bad+=1; print('BAD',sql,'got',len(got),'want',len(exp),r.stderr[:300])
if how!='scan': drop()
print(n,'queries',bad,'bad',hits,'rows matched',served,'served by the index')
sys.exit(bad>0 or (how!='scan' and served==0))
