"""in_between.py ICEBLOOD SEED N: N random IN lists, of rows too, and BETWEENs whose numbers have different types, selected and as conditions, in iceblood and DuckDB.
Both compare all the numbers as the one type that they have in common, so a FLOAT of 0.1 is IN (0.1, 1) but not IN (0.1, 1e1)."""
import collections,duckdb,json,random,subprocess,sys
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); C=R.choice; d=duckdb.connect(); n=collections.Counter()
TYPES=['float','double','decimal(4,1)','decimal(18,4)','smallint','integer','bigint','hugeint','ubigint']
VALUES=['0','1','2','0.1','0.3','0.7','1.5','2.5','-1','16777217','9007199254740992','9007199254740993']
def fits(v,t):
    try: d.execute(f"select '{v}'::{t}").fetchall(); return True
    except duckdb.Error: return False
FIT={t:[v for v in VALUES if fits(v,t)] for t in TYPES}
def number():
    if R.random()<.05: return 'null'
    if R.random()<.35: t=C(TYPES); return f"'{C(FIT[t])}'::{t}"
    return C(VALUES+['1e0','7e-1','1e1'])
for _ in range(N):
    t,y=C(TYPES),C(TYPES); rows=', '.join(f"('{v}'::{t})" for v in R.sample(FIT[t],R.randrange(1,len(FIT[t])+1))); no=C(['','','not '])
    c=f"x {no}in ({', '.join(number() for _ in range(R.randrange(1,6)))})" if R.random()<.6 else f"x {no}between {number()} and {number()}"
    if R.random()<.25: c=f"(x, {C(['1','y'])}) {no}in ({', '.join(f'({number()}, {C(['1','1','1',number()])})' for _ in range(R.randrange(2,6)))})"
    q=C([f'select x::varchar x, ({c})::varchar r from (select x, 1::{y} y from (values {rows}) t(x))',f"select x::varchar x, 'kept' r from (select x, 1::{y} y from (values {rows}) t(x)) where {c}"])
    try: want=sorted(map(list,d.execute(q).fetchall()),key=repr)
    except duckdb.Error: want=None
    p=subprocess.run([B,'--no-init','--mode','jsonlines',q],capture_output=True,text=True,timeout=60)
    got=None if p.returncode else sorted(([v['x'],v['r']] for v in map(json.loads,(l for l in p.stdout.splitlines() if l[:1]=='{'))),key=repr)
    k='same' if got==want else 'DuckDB refuses' if want is None else 'bad'; n[k]+=1
    if k=='bad' and n[k]<9: print('BAD',q,'\n   ours  ',got,p.stderr[:200],'\n   DuckDB',want)
print(seed,dict(n)); sys.exit(n['bad']>0)
