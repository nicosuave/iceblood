# time.py BIN [index]: six searches over the table of hn.py, three runs each, from a warm page cache. `index`
# makes an index first and tells how long that took and how large it is.
import os,re,resource,shutil,subprocess,sys,tempfile,time
B=sys.argv[1]; D=os.path.join(tempfile.gettempdir(),'hn'); lake=D+'/lake'; indexed=sys.argv[2:]==['index']
if indexed:
    # PyIceberg names metadata as a catalog does; a directory table that we change has numbers there.
    lake=tempfile.mkdtemp(prefix='hn-'); m=lake+'/hn/metadata'; os.makedirs(m)
    last=sorted(f for f in os.listdir(D+'/lake/hn/metadata') if f.endswith('.metadata.json'))[-1]
    shutil.copy(D+'/lake/hn/metadata/'+last,m+'/v1.metadata.json'); open(m+'/version-hint.text','w').write('1')
    t=time.time(); r=subprocess.run([B,'--warehouse',lake,'create index on hn using text (text)'],capture_output=True,text=True)
    if r.returncode: sys.exit('no index: '+r.stderr)
    u=resource.getrusage(resource.RUSAGE_CHILDREN)
    files=set(re.findall(r'"statistics-path":"file://([^"]+)"',open(m+'/v2.metadata.json').read()))
    print(f'index: {time.time()-t:.1f} s, {u.ru_utime+u.ru_stime:.1f} s of CPU, {sum(map(os.path.getsize,files))/1e6:.0f} MB, {u.ru_maxrss/1e6:.1f} GB of memory')
for q in ["hasToken(text, 'clickhouse')","hasAllTokens(text, 'postgres vacuum')","hasPhrase(text, 'garbage collector')","hasToken(text, 'python')","hasToken(text, 'the')","hasToken(text, 'zzzznever')"]:
    ts=[]
    for _ in range(3):
        t=time.time(); r=subprocess.run([B,'--warehouse',lake,'--stats',f'select count(*), max(id) from hn where {q}'],capture_output=True,text=True); ts.append(round((time.time()-t)*1000))
        if r.returncode: sys.exit(r.stderr)
    x=r.stdout+r.stderr; read=re.search(r'bytes_read: (\d+)',x); print(q,r.stdout.split('\n')[1],ts,'ms,',round(int(read[1])/1e6,1),'MB of data files')
if indexed:
    for f in files: os.remove(f)
    shutil.rmtree(lake)
