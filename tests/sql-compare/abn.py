# abn.py QDIR LAKE BIN...: best of 9 (3 processes of 3) per binary, interleaved
import subprocess,sys,glob,os,re
qd,lake,*bins=sys.argv[1:]; T=[0]*len(bins)
for f in sorted(glob.glob(qd+'/*.sql')):
    best=[[] for _ in bins]
    for _ in range(3):
        for i,b in enumerate(bins):
            o=subprocess.run([b,'--workers','4','--repeat','3','--folder',lake,'--file',f],capture_output=True,text=True); best[i]+=[int(x)/1000 for x in re.findall(r'time_us=(\d+)',o.stderr+o.stdout)]
    for i,b in enumerate(best): T[i]+=min(b)
    print(os.path.basename(f)[:-4],*['%.0f'%min(b) for b in best])
print('sum',*['%.0f'%t for t in T])
