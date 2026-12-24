"""lost_syn.py NAME=BIN.. PORT FOLDER SQL: a query over the plain HTTP store at PORT whose first SYN is lost.
A relay in front of the store starts with a full accept queue, so that Linux drops the SYN, and empties it as soon as the kernel has counted
the drop. The client's kernel repeats the SYN after 1 s. Prints the longest time of RUNS (5) with and without the loss, and the connects that
--stats says were raced. Linux only."""
import os,re,socket,subprocess,sys,tempfile,threading,time
*builds,port,folder,sql=sys.argv[1:]
def drops():
    names,values=[l.split() for l in open('/proc/net/netstat') if l.startswith('TcpExt:')]
    return int(values[names.index('ListenDrops')])
def pump(a,b):
    try:
        while d:=a.recv(1<<16): b.sendall(d)
    except OSError: pass
    for s in (a,b):
        try: s.shutdown(socket.SHUT_RDWR)
        except OSError: pass
def serve(door):
    while True:
        try: c,_=door.accept()
        except OSError: return
        s=socket.create_connection(('127.0.0.1',int(port)))
        for a,b in ((c,s),(s,c)): threading.Thread(target=pump,args=(a,b),daemon=True).start()
def run(bin,lose):
    door=socket.socket(); door.bind(('127.0.0.1',0)); door.listen(0 if lose else 256); at=door.getsockname()[1]
    filler=[]
    if lose:
        while True:
            f=socket.socket(); f.settimeout(.2)
            try: f.connect(('127.0.0.1',at)); filler.append(f)
            except TimeoutError: f.close(); break
    before=drops()
    env=dict(PATH=os.environ['PATH'],HOME=tempfile.gettempdir(),TZ='UTC',AWS_ENDPOINT_URL=f'http://127.0.0.1:{at}',AWS_ACCESS_KEY_ID='x',AWS_SECRET_ACCESS_KEY='y',AWS_REGION='us-east-1')
    start=time.time(); p=subprocess.Popen([bin,'--stats','--no-init','--folder',folder,sql],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    if lose:
        while drops()==before and p.poll() is None: time.sleep(.001)
        for _ in filler: door.accept()[0].close()
        door.listen(256)
    lost=drops()-before
    threading.Thread(target=serve,args=(door,),daemon=True).start()
    out,err=p.communicate(timeout=60); took=time.time()-start; door.close()
    for f in filler: f.close()
    if p.returncode: print(err[-300:])
    raced=re.search(r'\braces: (\d+)',err)
    return took,out.split('time_us')[0] if p.returncode==0 else None,lost,int(raced[1]) if raced else 0
first=None; bad=0
for lose in (False,True):
    for build in builds:
        name,_,bin=build.rpartition('=')
        got=[run(bin,lose) for _ in range(int(os.environ.get('RUNS','5')))]
        first=first or got[0][1]; bad+=sum(g[1] is None or g[1]!=first or lose and not g[2] for g in got)
        print(f"{name:>8}, {'first SYN lost' if lose else 'none lost':>14}: {max(g[0] for g in got):5.2f} s, SYNs lost {[g[2] for g in got]}, connects raced {[g[3] for g in got]}",flush=True)
print(bad,'bad'); sys.exit(bad>0)
