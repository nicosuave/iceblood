"""lossy_dns.py NAME=BIN.. PORT FOLDER SQL: one query over the plain HTTP store at PORT, whose name a DNS server of this script resolves.
The process sees a resolv.conf like that of a Kubernetes pod (ndots:5, four search domains). The server drops the Nth packet of a run,
or none. Prints DNS packets and time for each build and worker count. Linux, needs root: it mounts over /etc/resolv.conf in a namespace.
RUNS=5 repeats; the longest time is printed."""
import os,socket,struct,subprocess,sys,tempfile,threading,time
*builds,port,folder,sql=sys.argv[1:]
NAME='s3.region.example'; IP='127.0.0.53'
state=dict(seen=0,drop=0)
def serve(sock):
    while True:
        q,peer=sock.recvfrom(4096); state['seen']+=1
        if state['seen']==state['drop']: continue
        at,labels=12,[]
        while q[at]: labels.append(q[at+1:at+1+q[at]].decode().lower()); at+=q[at]+1
        end=at+5; kind=struct.unpack('>H',q[at+1:at+3])[0]; known='.'.join(labels)==NAME
        answer=b'\xc0\x0c'+struct.pack('>HHIH4s',1,1,5,4,socket.inet_aton('127.0.0.1')) if known and kind==1 else b''
        sock.sendto(q[:2]+struct.pack('>HHHHH',0x8180 if known else 0x8183,1,bool(answer),0,0)+q[12:end]+answer,peer)
sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); sock.bind((IP,53)); threading.Thread(target=serve,args=(sock,),daemon=True).start()
conf=tempfile.NamedTemporaryFile('w',suffix='.conf'); conf.write(f'nameserver {IP}\nsearch pod.svc.cluster.example svc.cluster.example cluster.example internal.example\noptions ndots:5\n'); conf.flush()
env=dict(PATH=os.environ['PATH'],HOME=tempfile.gettempdir(),TZ='UTC',AWS_ENDPOINT_URL=f'http://{NAME}:{port}',AWS_ACCESS_KEY_ID='x',AWS_SECRET_ACCESS_KEY='y',AWS_REGION='us-east-1')
first=None; bad=0
for drop in (0,1,2,3,12):
    for build in builds:
        name,_,bin=build.rpartition('=')
        for workers in ('4','16','64'):
            most=packets=0
            for _ in range(int(os.environ.get('RUNS','3'))):
                state.update(seen=0,drop=drop); start=time.time()
                r=subprocess.run(['unshare','-m','sh','-c','mount --bind "$0" /etc/resolv.conf && exec "$@"',conf.name,bin,'--workers',workers,'--no-init','--folder',folder,sql],env=env,capture_output=True,text=True,timeout=90)
                most=max(most,time.time()-start); packets=max(packets,state['seen'])
                got=r.stdout.split('time_us')[0].strip() if r.returncode==0 else r.stderr.strip()[-300:]
                first=first or got
                if r.returncode or got!=first: bad+=1; print('differs:',got)
            print(f"{name:>6} {workers:>3} workers, {'packet %d lost'%drop if drop else 'none lost':>14}: {packets:4} packets, {most:5.2f} s",flush=True)
print(bad,'bad'); sys.exit(bad>0)
