# usage: ab.py QDIR LAKE BIN_A BIN_B : best of 5 of each, interleaved
import subprocess,sys,glob,os,re
qd,lake,*bins=sys.argv[1:5]
tot=[0,0]; rows=[]
for f in sorted(glob.glob(qd+'/*.sql')):
    best=[]
    for b in bins:
        o=subprocess.run([b,'--workers','4','--repeat','5','--folder',lake,'--file',f],capture_output=True,text=True)
        t=[int(x) for x in re.findall(r'time_us=(\d+)',o.stderr+o.stdout)]
        best.append(min(t)/1000 if t else -1)
    tot[0]+=best[0]; tot[1]+=best[1]; rows.append((os.path.basename(f)[:-4],*best))
for n,a,b in sorted(rows,key=lambda r:r[2]-r[1]):
    if abs(a-b)>max(8,.12*a): print(f'{n} {a:.0f} -> {b:.0f}')
print('total %.0f -> %.0f ms'%tuple(tot))
