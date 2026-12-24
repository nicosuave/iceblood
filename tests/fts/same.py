# same.py BIN LAKE TABLE ID TEXT N [SEED]: N random rankings over an indexed table that is too large for rank.py, by BIN with its text index and
# without. Words come from random rows, many of them in fewer rows than there are pieces of lengths. Tables over 65,536 rows have
# their lengths in several pieces, which is what this is for: 4 million rows take 15 seconds for each ranking.
import random,re,subprocess,sys
from collections import Counter
B,L,T,I,C,N=*sys.argv[1:6],int(sys.argv[6]); R=random.Random(sys.argv[7] if len(sys.argv)>7 else 1)
def run(*o):
    r=subprocess.run([B,'--folder',L,*o],capture_output=True,text=True)
    if r.returncode: raise SystemExit(r.stderr)
    return r.stdout.split('\n')[1:-1],r.stderr
texts=run(f"select replace({C}, chr(10), ' ') from {T} where {I} % 97 = {R.randrange(97)} and {C} is not null limit 20000")[0]
seen=Counter(w.lower() for x in texts for w in re.findall('[A-Za-z0-9]+',x)); once=[w for w in seen if seen[w]==1]; often=[w for w in seen if seen[w]>1]; rare=[]; few=max(8,int(run(f'select count(*) from {T}')[0][0])>>16)
while len(rare)<30:
    w=R.choice(once)
    if int(run(f"select count(*) from {T} where hasToken({C}, '{w}')")[0][0])<few: rare.append(w)
bad=0; chose=0; part=0
for _ in range(N):
    q=' '.join(R.choice(x) for x in R.choice([[rare],[rare],[rare,rare],[rare,often],[once],[once,often],[often,often,once]])); f=f"bm25({C}, '{q}')"
    s=R.choice([f'select {f} r, {I} from {T} order by r desc nulls last limit {R.choice([1,5,20])}',f"select {I}, {f} r from {T} where hasAllTokens({C}, '{q}') order by {I} limit 3000"])
    if ' limit 3000' not in s: s=f'select r from ({s})'
    a,told=run('--stats',s); b,_=run('--without','text-index',s); m=re.search(r'by (\d+) of (\d+) pieces',told); chose+=m is not None; part+=m is not None and m[1]!=m[2]
    if a!=b: bad+=1; print('BAD',s)
print(f'{N} rankings {bad} bad, {chose} with rows that the index chose, {part} of those without all lengths'); sys.exit(bad>0)
