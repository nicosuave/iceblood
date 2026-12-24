# cores.py BIN LAKE QDIR: how many cores each query keeps busy, most idle time first. For a machine with 4.
import subprocess,glob,os,re,resource,sys
rows=[]
for f in sorted(glob.glob(sys.argv[3]+'/*.sql')):
    a=resource.getrusage(resource.RUSAGE_CHILDREN); o=subprocess.run([sys.argv[1],'--workers','4','--repeat','4','--folder',sys.argv[2],'--file',f],capture_output=True,text=True).stderr
    b=resource.getrusage(resource.RUSAGE_CHILDREN); w=sum(map(int,re.findall(r'time_us=(\d+)',o)))/1e6; u=b.ru_utime-a.ru_utime; s=b.ru_stime-a.ru_stime
    rows.append((os.path.basename(f)[:-4],w/4*1000,(u+s)/w,s/(u+s),(4-(u+s)/w)*w/4*1000/4))
print('wall %.0f idle-equivalent %.0f'%(sum(r[1] for r in rows),sum(r[4] for r in rows)))
for r in sorted(rows,key=lambda r:-r[4])[:32]: print('%s wall %.0f cpus %.2f sys %.0f%% idle %.0f'%(r[0],r[1],r[2],100*r[3],r[4]))
