#!/usr/bin/env python3
"""What late answers cost, and what hedging saves: one object read in 400 ranges at once from a simulated store.

usage: stalls.py S3SIM ICEBLOOD [OTHER_ICEBLOOD] [--rounds N]

Some bodies stop for 200 ms, as TCP does on Linux until it sends a lost segment again, or some first bytes come late. Checks
the bytes read. Without late answers there must be no hedges, on a fast link or a full one."""
import argparse,hashlib,os,random,re,socket,statistics,subprocess,tempfile,time,urllib.request
ap=argparse.ArgumentParser(); ap.add_argument('sim'); ap.add_argument('bins',nargs='+'); ap.add_argument('--rounds',type=int,default=9); a=ap.parse_args()
KB=500; SIZE=400*KB*1024
# Per 1,000 answers: bodies that stop, first bytes that are late; MB/s of the link.
CASES=[(0,0,300),(0,0,2000),(10,0,2000),(30,0,2000),(0,20,2000)]
def port():
    with socket.socket() as s: s.bind(('127.0.0.1',0)); return s.getsockname()[1]
bad=0
with tempfile.TemporaryDirectory(prefix='iceblood-stalls-') as d:
    os.mkdir(f'{d}/b'); data=os.urandom(SIZE); open(f'{d}/b/o','wb').write(data); want=hashlib.sha256(data).hexdigest(); p=port()
    env={'PATH':os.environ['PATH'],'HOME':d,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{p}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
    sim=subprocess.Popen([a.sim,'--port',str(p),d],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try: socket.create_connection(('127.0.0.1',p)).close(); break
            except OSError: time.sleep(.05)
        op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for stall,late,link in CASES:
            op.open(urllib.request.Request(f'http://127.0.0.1:{p}/_sim/set?latency-us=20000&jitter-us=8000&conn-mbps=90&total-mbps={link}&stall-permille={stall}&stall-us=200000&tail-permille={late}&tail-us=50000',data=b'',method='POST')).read()
            took={b:[] for b in a.bins}; sent={b:[0,0,0] for b in a.bins}
            for _ in range(a.rounds):
                for b in random.sample(a.bins,len(a.bins)):
                    r=subprocess.run([b,'--no-init','--stats','fetch','s3://b/o',str(KB)],capture_output=True,text=True,env=env); o=r.stdout+r.stderr
                    if r.returncode: raise SystemExit(o)
                    if want not in o: print('WRONG BYTES',b); bad+=1
                    took[b].append(int(re.search(r'time_us=(\d+)',o)[1])/1000)
                    for i,k in enumerate(('hedges','hedge_wins','hedge_waste')): sent[b][i]+=int(re.search(k+r': (\d+)',o)[1])
            print(f'{stall} stalled and {late} late of 1000, {link} MB/s')
            for b in a.bins:
                t=sorted(took[b]); print(f'  {os.path.basename(b)}: median {statistics.median(t):.0f} ms, slowest {t[-1]:.0f}, hedges {sent[b][0]/a.rounds:.1f}, won {sent[b][1]/a.rounds:.1f}, {sent[b][2]/a.rounds/1e6:.1f} MB twice',flush=True)
            if stall==late==0 and sent[a.bins[0]][0]>a.rounds: print('HEDGES WITHOUT NEED'); bad+=1
    finally: sim.kill(); sim.wait()
raise SystemExit(1 if bad else 0)
