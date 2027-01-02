# fields.py BIN SEED N: random rankings by bm25f, and by weighted sums of bm25, over two or three columns of a table made from that of mk.py, against the formula written again here,
# without indexes, with one on some of the columns, with one on each, and with rows added and deleted since. Prints for how many an index chose the rows.
import csv,io,json,math,os,random,shutil,subprocess,sys,tempfile
from collections import Counter
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__))); import ref
B,S,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); D=os.path.join(tempfile.gettempdir(),'fts'); R=random.Random(S); csv.field_size_limit(10**9)
V=json.load(open(D+'/vocab.json')); lake=tempfile.mkdtemp(prefix='fts-'); os.symlink(D+'/lake/docs',lake+'/docs'); C=['title','body','tag']
def run(*o):
    r=subprocess.run([B,'--folder',lake,*o],capture_output=True,text=True)
    if r.returncode: sys.exit(f'{o}: {r.stderr}')
    return r
rows="select id, case when id % 7 = 3 then null else left(s, 60) end as title, case when id % 11 = 5 then null else substr(s, 30) end as body, case when id % 3 = 0 then left(s, 12) when id % 5 = 1 then '' end as tag from docs"
run(f'create table two as {rows} where id % 10 < 8')
def load():
    global docs,NN,AVG,DF
    all=list(csv.reader(io.StringIO(run("select id, title is null, body is null, tag is null, coalesce(title, ''), coalesce(body, ''), coalesce(tag, '') from two").stdout,newline='')))[1:]
    docs={}; NN={}; AVG={}; DF={}
    for by in (None,'english'): docs[by]={int(r[0]):{c:None if r[1+k]=='true' else Counter(ref.stems(r[4+k],by)) for k,c in enumerate(C)} for r in all}
    for by,d in docs.items():
        for c in C:
            has=[x[c] for x in d.values() if x[c] is not None]; NN[c]=len(has); AVG[c]=sum(sum(x.values()) for x in has); DF[by,c]=Counter(w for x in has for w in x)
def bm25f(d,q,cols,ws,by):
    if all(d[c] is None for c in cols): return None
    n=max(NN[c] for c in cols); avg=sum(w*AVG[c] for c,w in zip(cols,ws))/n; size=sum(w*sum(d[c].values()) for c,w in zip(cols,ws) if d[c] is not None); s=0.0
    for t in q:
        tf=sum(w*d[c][t] for c,w in zip(cols,ws) if d[c] is not None)
        if tf: df=max(DF[by,c][t] for c in cols); x=math.log(1+(n-df+.5)/(df+.5)); s+=x-x/(1+tf/(1.2*(.25+.75*size/avg)))
    return s
def plus(d,q,cols,ws,by):
    if any(d[c] is None for c in cols): return None
    s=0.0
    for c,w in zip(cols,ws):
        for t in q:
            if d[c][t]: n=NN[c]; x=math.log(1+(n-DF[by,c][t]+.5)/(DF[by,c][t]+.5)); s+=w*(x-x/(1+d[c][t]/(1.2*(.25+.75*sum(d[c].values())/(AVG[c]/n)))))
    return s
load(); bad=0; chose=0
STEPS=[[],['create index on two using text (title)'],['create index on two using text (body)','create index on two using text (tag)',"create index on two using text (title) with (stemmer = 'english')","create index on two using text (body) with (stemmer = 'english')"],
    ["alter table two set tblproperties ('iceblood.index.follow' = 'false')",f'insert into two {rows} where id % 10 = 8','delete from two where id % 13 = 4'],['reindex two']]
for k,step in enumerate(STEPS):
    for q in step: run(q)
    if k==3: load()
    for _ in range(N//len(STEPS)):
        cols=R.sample(C,R.choice([1,2,2,2,3])); ws=[R.choice([1,2,.5,3.25]) for _ in cols]; by=R.choice([None,None,'english']); some=R.random()<.3
        text=' '.join(R.choice(V[:30]) if R.random()<.4 else R.choice(V[:3000]) if R.random()<.7 else R.choice(V) for _ in range(R.randrange(1,4))); q=ref.stems(text,by)
        if some: ws=[1]*len(cols)
        f=f"bm25f([{', '.join(cols)}], '{text}'"+('' if some else f", [{', '.join(map(str,ws))}]")+('' if by is None else f", '{by}'")+')'; n=R.choice([1,10,200]); low=R.random()<.3; score=bm25f
        if R.random()<.4: score=plus; f=' + '.join(f"{w} * bm25({c}, '{text}'"+('' if by is None else f", '{by}'")+')' for c,w in zip(cols,ws))
        sql=f"select id, {f} r from two"+(' where id % 4 = 1' if low else '')+f" order by r desc nulls last, id limit {n}"; r=run('--stats',sql)
        want=sorted((s is None,-(s or 0),i) for i,d in docs[by].items() if not low or i%4==1 for s in [score(d,q,cols,ws,by)])[:n]
        got=[(int(a),None if b=='NULL' or b=='' else float(b)) for a,b in list(csv.reader(io.StringIO(r.stdout)))[1:]]
        # The last digits may differ, so rows that close may change places.
        ok=len(got)==len(want) and len({g[0] for g in got})==len(got)
        for (i,s),w in zip(got,want):
            t=score(docs[by][i],q,cols,ws,by); ok=ok and (s is None)==w[0]==(t is None) and (s is None or abs(s-t)<1e-9 and abs(s+w[1])<1e-9)
        out=r.stdout+r.stderr; chose+='the text index chose' in out
        if not ok: bad+=1; print('BAD',k,sql,got[:3],want[:3])
os.unlink(lake+'/docs'); shutil.rmtree(lake); print(f'seed {S}: {N} rankings {bad} bad, {chose} with rows that an index chose'); sys.exit(bad>0 or chose==0)
