# warm.py QDIR LAKE NAME=BIN... : over HTTPS S3, each query repeated in one process; env R repeats, Q=
from place import HERE
import sys,os,glob,subprocess,re,random
qd,lake,*bs=sys.argv[1:]; R=os.environ.get('R','6'); only=os.environ.get('Q'); T={}; P={}
for f in sorted(glob.glob(qd+'/*.sql')):
    n=os.path.basename(f)[:-4]
    if only and n not in only.split(','): continue
    a={}; line=n
    for x in random.sample(bs,len(bs)):
        k,b=x.split('='); r=subprocess.run([HERE+'/ib.sh',b,lake,'--repeat',R,'--file',f],capture_output=True,text=True)
        if r.returncode: print(n,k,r.stderr[-300:]); continue
        t=[int(v)/1e3 for v in re.findall(r'time_us=(\d+)',r.stdout+r.stderr)]
        body=[l for l in r.stdout.split('\n') if 'time_us' not in l]; a[k]=body
        T.setdefault(k,[0]*int(R)); T[k]=[p+q for p,q in zip(T[k],t)]
        line+=f"  {k} "+' '.join(f'{v:.0f}' for v in t)
    if len(set(map(str,a.values())))>1: line+=' ANSWERS DIFFER'
    print(line,flush=True)
for k,v in T.items(): print('TOTAL',k,' '.join(f'{x:.0f}' for x in v))
