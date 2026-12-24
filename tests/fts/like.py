# like.py BIN SEED N: random LIKE, ILIKE, contains, starts_with, ends_with and regular expressions over the table of mk.py, cut from its texts, with
# a text index and without. The last line tells how many the index helped with; none is a failure.
import json,os,random,re,subprocess,sys,tempfile,pyarrow.parquet as pq
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__))); import index
B,S,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); D=os.path.join(tempfile.gettempdir(),'fts'); R=random.Random(S)
T=[r['s'] for r in pq.read_table(D+'/docs.parquet').to_pylist() if r['s']]; lake,drop=index.over(B,D,'index')
def cut(most=14):
    while True:
        t=R.choice(T); n=R.randrange(2,most); i=R.choice([0,max(len(t)-n,0),R.randrange(len(t))]); x=t[i:i+n]
        if x and '\x00' not in x: return x,i==0,i+n>=len(t)
def case(x): return R.choice([x,x,x.upper(),x.lower(),x.swapcase()])
def quote(x): return "'"+x.replace("'","''")+"'"
def like():
    x,a,z=cut(); x=''.join(R.choice(['\\'+c]) if c in '%_\\' else R.choice(['_','%',c]) if R.random()<.06 else c for c in x)
    p=('' if a and R.random()<.5 else '%')+x+('' if z and R.random()<.5 else '%')
    if R.random()<.2: p+=cut(8)[0].replace('\\','').replace('%','').replace('_','')+'%'
    how=R.choice(['s like','s like','s ilike','lower(s) like']); return f"{how} {quote(case(p) if how=='s ilike' else p.lower() if 'lower' in how else p)} escape '\\'"
def regex(deep=1):
    out=''
    for _ in range(R.randrange(1,4)):
        x=re.escape(cut(9)[0]).replace('\\\n','\\n'); k=R.randrange(9)
        if k==0 and deep: x='(?:'+'|'.join(regex(0) for _ in range(R.randrange(2,4)))+')'
        elif k==1: x=re.escape(R.choice(T)[0]).replace('\\\n','\\n')+R.choice(['?','*','+','{0,2}'])
        elif k==2: x=R.choice(['.*','\\s+','[a-z]+','\\b','.','[^x]?'])
        elif k==3: x='('+x+')'+R.choice(['','?','+'])
        out+=x+R.choice(['','.*','.*'])
    return out
def one():
    k=R.randrange(8)
    if k<4: return like()
    if k<6: return f"regexp_matches(s, {quote(case(regex()) if (i:=R.random()<.3) else regex())}{', '+quote('i') if i else ''})"
    x,a,z=cut(); f=R.choice(['contains']+['starts_with']*a+['ends_with']*z); return f'{f}(s, {quote(x)})'
def run(q,*o): return subprocess.run([B,'--folder',lake,*o,q],capture_output=True,text=True)
bad=0; helped=0; found=0; refused=0
for _ in range(N):
    q=one(); q=R.choice([q,q,q,f'({q} or {one()})',f'{q} and {one()}',f"({q} or hasToken(s, 'data'))",f'not {q}']); q=f'select id from docs where {q} order by id'
    a,b=run(q,'--stats'),run(q,'--without','text-index'); x=re.search(r'searched: (\d+)',a.stdout+a.stderr); helped+=x is not None and x[1]!='0'
    if a.returncode or b.returncode:
        refused+=1
        if a.returncode!=b.returncode: bad+=1; print('BAD',q,a.stderr[:200],b.stderr[:200])
        continue
    found+=b.stdout.count('\n')-1
    if a.stdout!=b.stdout: bad+=1; print('BAD',q,a.stdout.count('\n'),b.stdout.count('\n'))
drop(); print(f'seed {S}: {N} filters {bad} bad, {found} rows found, {helped} helped by the index, {refused} refused by both'); sys.exit(bad>0 or helped==0)
