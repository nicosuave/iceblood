# without.py BIN LAKE SEED FILES...: runs every query with all shortcuts, with each one off, and with random sets off;
# answers against DuckDB's. Prints for how many queries each switch changed what was done.
import os,sys,random,collections
files=sys.argv[4:]; seed=int(sys.argv[3]); combos=2
sys.argv=[sys.argv[0],sys.argv[1],sys.argv[2],'/nonexistent']
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'cmp.py')).read())
S='skip counts ahead keys bar winners joined-winners late-joins early-groups fuse semi share plainly ranks text-index screen whole-windows parts leaps gather together window-limit empty'.split()
rnd=random.Random(seed); runs=bad=0; moved=collections.Counter()
def go(q,off):
    p=subprocess.run([b,'--folder',lake,'--stats',*(['--without',','.join(off)] if off else []),q],capture_output=True,text=True,timeout=120)
    if p.returncode or 'time_us' not in p.stderr: raise Exception(p.stderr.strip()[-300:] or f'rc {p.returncode}')
    t=re.sub(r'time_us=\d+','',p.stderr); t='\n'.join(re.sub(r'ScanStats.*',' '.join(re.findall(r'(?:files|files_pruned|groups_pruned|pages_pruned|proven|past_bar): \d+',l)),l) for l in t.split('\n') if 'Transport' not in l)
    return [r for r in csv.reader(io.StringIO(p.stdout))][1:],t
def good(g,x,q,off):
    if eq(g,x) or anyeq(g,x): return True
    q2=re.sub(r'\blimit\s+\d+\s*$','',q,flags=re.I)
    return q2!=q and len(g)==len(x) and anyeq(go(q2,off)[0],duck(q2))
for f in files:
    q=open(f).read().strip().rstrip(';'); x=duck(q); q='\n'+q
    base=None
    for off in [[]]+[[s] for s in S]+[rnd.sample(S,rnd.randint(2,8)) for _ in range(combos)]+[S]:
        runs+=1
        try:
            g,t=go(q,off); ok=good(g,x,q,off)
        except Exception as e: ok=False; g=[]; print('ERR',str(e)[:200].replace('\n',' '))
        if not ok: bad+=1; print('BAD',f,','.join(off),len(g),len(x),flush=True); continue
        if not off: base=t
        elif len(off)==1 and base and t!=base: moved[off[0]]+=1
print('runs',runs,'bad',bad,dict(moved))
