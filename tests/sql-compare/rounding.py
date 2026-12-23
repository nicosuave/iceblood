# round() of doubles, near and on midpoints. BIN SEED N(values)
from place import TESTS
import sys,random,subprocess,duckdb,csv,io
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); bad=0
for p in (-3,-1,0,1,2,3,4,6,10,15):
    xs=[R.choice([lambda:R.randrange(-10**6,10**6)/10**R.randrange(0,7), lambda:(R.randrange(-10**5,10**5)*2+1)/2/10**max(p,0), lambda:R.uniform(-1e4,1e4), lambda:R.uniform(-1,1)*10**R.randrange(-20,300)])() for _ in range(N)]
    q=f"select x, round(x,{p}) from (values "+','.join(f"({x!r}::double)" for x in xs)+") v(x)"
    want=[float(r[1]) for r in c.execute(q).fetchall()]
    r=subprocess.run([B,'--warehouse',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True); got=[float(x[1]) for x in list(csv.reader(io.StringIO(r.stdout)))[1:]]
    d=[(x,g,w) for x,g,w in zip(xs,got,want) if g!=w]; bad+=len(d)
    if d or len(got)!=len(want): print(p,len(got),d[:4],r.stderr[:200])
print('bad',bad,'of',N*10)
sys.exit(bool(bad))
