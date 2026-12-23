from place import HERE
import sys; sys.argv=['x',sys.argv[1],'0','0']+sys.argv[2:]
exec(open(HERE+'/fuzz.py').read().split("if __name__")[0])
for q in sys.argv[4:] or sys.stdin.read().split('\n'):
    if not q.strip(): continue
    k=lambda rs:collections.Counter(tuple(norm(v) for v in r) for r in rs)
    try: e=k([[txt(v) for v in r] for r in con.execute(q).fetchall()])
    except Exception as x: e=str(x)[:100]
    st,g=ours(q); g=k(g) if g is not None else st
    if e==g: print('same',q[:150])
    elif isinstance(e,str) or isinstance(g,str): print('**',q[:150],'\n   duck',str(e)[:200],'\n   ours',str(g)[:200])
    else: print('** ',q[:150],'\n   duck',[tuple(v[1] for v in a)+(n,) for a,n in list((e-g).items())[:4]],'\n   ours',[tuple(v[1] for v in a)+(n,) for a,n in list((g-e).items())[:4]])
