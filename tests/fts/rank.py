# rank.py BIN SEED N [scan|index|fresh|holes]: random bm25 searches over the table of mk.py, against the formula written again here.
import csv,io,json,math,os,random,re,subprocess,sys,tempfile,pyarrow.parquet as pq
from collections import Counter
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__))); import ref,index
B,seed,n=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); D=os.path.join(tempfile.gettempdir(),'fts'); R=random.Random(seed); how=sys.argv[4] if len(sys.argv)>4 else 'scan'; lake=D+'/lake'
if how!='scan': lake,drop=index.over(B,D,how)
rows=pq.read_table(D+'/docs.parquet').to_pylist(); rows=[r for r in rows if how!='holes' or r['id']%5!=1]; V=json.load(open(D+'/vocab.json')); csv.field_size_limit(10**9)
DS={by:{r['id']:Counter(ref.stems(r['s'],by)) for r in rows if r['s'] is not None} for by in (None,'english')}; docs=DS[None]; G={r['id']:r['g'] for r in rows}; TEXT={r['id']:r['s'] for r in rows}
size={i:sum(c.values()) for i,c in docs.items()}; N=len(docs); avg=sum(size.values())/N; DF={by:Counter(w for c in d.values() for w in c) for by,d in DS.items()}; df=DF[None]
def score(i,q):
    s=0.0; norm=1.2*(0.25+0.75*size[i]/avg)
    for w in q:
        if docs[i][w]: x=math.log(1+(N-df[w]+.5)/(df[w]+.5)); s+=x-x/(1+docs[i][w]/norm)
    return s
def words():
    q=[]
    for _ in range(R.randrange(1,5)): q.append(R.choice(V[:30]) if R.random()<.4 else R.choice(V) if R.random()<.5 else R.choice(V[:3000]))
    if R.random()<.1: q.append(q[0])
    if R.random()<.1: q.append('zzzznever')
    if R.random()<.03: q=['']
    return ' '.join(q)
# The table itself, or what passes its rows on: scores must be the same.
def run(*o): return subprocess.run([B,'--folder',lake,*o],capture_output=True,text=True)
subprocess.run([B,'--folder',lake,'create or replace view docs_v as select g, s as body, id as num from docs'],check=True,capture_output=True)
WAYS=['docs','docs','docs','(select * from docs) docs','(select id, t as s, g from (select id, g, s as t from docs) x) docs','(with d as (select s, g, id from docs) select * from d) docs',
    '(select num as id, g, body as s from docs_v) docs','docs_v docs (g, s, id)','(with d as (select * from docs) select a.id, b.g, a.s from d a join d b on a.id = b.id) docs',
    '(select * from docs where g < 5 union all select * from docs where g >= 5) docs']
def over(q): return q.replace('from docs','from '+R.choice(WAYS))
bad=0; found=0; served=0; quick=0; short=0; told=0; chose=0
for _ in range(n):
    # Of words, or of stems.
    by_=R.choice([None,None,'english']); docs,df=DS[by_],DF[by_]; more='' if by_ is None else f", '{by_}'"
    text=words(); q=ref.stems(text,by_); k=R.choice([1,10,100,3000]); skip=R.choice([0,0,0,1,7,2500]); form=R.choice(['top','top','g','one','any','all','need','phrase','like','rare']); by=1 if form=='all' else R.choice([1,1,1,2.5])
    # Words that a row has to have, some of them of the score, in its order for a phrase.
    if form=='phrase' and R.random()<.7:
        x=re.findall('[A-Za-z0-9]+',TEXT[R.choice(list(docs))])[:6]; text=' '.join(x[:R.randrange(1,4)]) or text; q=ref.stems(text,by_)
    ask=' '.join(R.sample(text.split(),R.randrange(1,min(3,len(text.split()))+1))+R.sample(V[:40],R.choice([0,0,1]))) if form=='need' and text.split() else text; aq=ref.stems(ask,by_); bit=R.choice(V[:300])[:R.choice([1,2,4,5])]
    run_=lambda i: (lambda w: any(w[j:j+len(aq)]==aq for j in range(len(w))))(ref.stems(TEXT[i],by_)) if aq else False
    f=f"bm25(s, '{text}'{more})"; where={'one':f'id % 7 < 3 and g < 8','need':f"hasAllTokens(s, '{ask}'{more})",'phrase':f"hasPhrase(s, '{ask}'{more})",'like':f"s like '%{bit}%'",'rare':'id between 5000 and 5300 and s is not null','top':R.choice(['s is not null','true']),'g':'g = 3 and s is not null','any':f"hasAnyTokens(s, '{text}'{more})",'all':f'{f} > 0'}[form]
    ids=[i for i in docs if form=='top' or (form=='g' and G[i]==3) or (form in('any','all') and any(docs[i][w] for w in q)) or (form=='one' and i%7<3 and G[i]<8) or (form=='need' and aq and all(docs[i][w] for w in aq)) or (form=='phrase' and run_(i)) or (form=='like' and bit in TEXT[i]) or (form=='rare' and 5000<=i<=5300)]
    # Rows without a text have no score and come last, after more rows than any of these asks for.
    want=sorted(((-by*score(i,q),i) for i in ids)); want=want if form=='all' else want[skip:skip+k]
    if by!=1: f=f'{by} * {f}'
    sql=f"select id, {f} as r from docs where {where} order by "+('id' if form=='all' else f'r desc nulls last, id limit {k} offset {skip}')
    if form=='all': want.sort(key=lambda x:x[1])
    sql=over(sql); r=run('--stats',sql)
    got=[(int(x[0]),float(x[1])) for x in list(csv.reader(io.StringIO(r.stdout)))[1:]] if r.returncode==0 else []
    # The last digits may differ, so rows that close may change places.
    ok=r.returncode==0 and len(got)==len(want) and all(abs(g[1]+w[0])<1e-9 and abs(by*score(g[0],q)-g[1])<1e-9 for g,w in zip(got,want)) and len({g[0] for g in got})==len(got)
    found+=len(got); served+=bool(re.search(r'answered: [1-9]',r.stdout+r.stderr)); told+='knows how many texts' in r.stdout+r.stderr; chose+='the text index chose' in r.stdout+r.stderr
    # A top of fewer rows than have a word looks at those alone.
    if form!='all': late='too few rows have a word' in r.stdout+r.stderr; short+=late; quick+=how!='scan' and not late and len(q)>0
    f=f"bm25(s, '{text}'{more})"
    # Beside other readers of the text, which must get the text itself.
    t2=words(); q2=ref.stems(t2,by_); bit=R.choice(V[:200])[:2]; S=[r for r in rows if r['s'] is not None and bit in r['s']]
    extra=[(f"select id, {f} a, bm25(s, '{t2}'{more}) b, s from docs where s like '%{bit}%' order by a desc, b desc, id limit 5",
            [(i,a,b,s) for a,b,i,s in sorted([(score(r['id'],q),score(r['id'],q2),r['id'],r['s']) for r in S],key=lambda x:(-round(x[0],9),-round(x[1],9),x[2]))[:5]]),
           (f"select count(*), sum({f}), sum(length(s)), sum(bm25(s, '{t2}'{more})) from docs where s like '%{bit}%'",[(len(S),sum(score(r['id'],q) for r in S),sum(len(r['s']) for r in S),sum(score(r['id'],q2) for r in S))]),
           (f"select g, max({f}), max(s) from docs where hasAnyTokens(s, '{text} {t2}'{more}) group by g order by g",
            [(g,max(score(r['id'],q) for r in rs),max((r['s'] for r in rs),key=str.encode)) for g in range(10) for rs in [[r for r in rows if r['s'] is not None and r['g']==g and any(docs[r['id']][w] for w in q+q2)]] if rs])]
    sql2,want2=R.choice(extra); sql2=over(sql2); r2=run(sql2)
    got2=list(csv.reader(io.StringIO(r2.stdout,newline='')))[1:]
    def same(a,b): return a==b if isinstance(b,str) else abs(float(a)-b)<=1e-9*max(1,abs(b))
    if r2.returncode or len(got2)!=len(want2) or not all(len(a)==len(b) and all(map(same,a,b)) for a,b in zip(got2,want2)): ok=False; print('ALSO',sql2,str(got2)[:300],str(want2)[:300],r2.stderr[:200])
    if not ok: bad+=1; print('BAD',sql,got[:3],want[:3],r.stderr[:300])
run('drop view docs_v')
if how!='scan': drop()
print(n,'searches',bad,'bad',found,'rows',served,'ranked by the index,',told,'with its totals,',chose,'with rows it chose,',quick,'tops found among the rows with a word,',short,'not'); sys.exit(bad>0 or (how!='scan' and (served==0 or told<n//2)))
